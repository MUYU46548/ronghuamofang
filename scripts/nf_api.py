# -*- coding: utf-8 -*-
"""NovelForge 本地 API 服务（GUI 化 P0 + 实时流式输出）。

零依赖（stdlib http.server），与 orchestrator/审批/打回/精修函数级复用，
不经过 Hermes 子进程。端点总览：

GET  /health              存活 + 当前 job
GET  /license            许可协议状态（acked/required/stale）—— 未确认时**唯一**可读的站内端点之一
POST /license/ack         {agree:true} → 记录同意（仅桌面端 GUI 双因子来源；外部 Agent 不能代签）
GET  /state               progress + gates + 成本汇总 + 最近 job + 形态自报（form/runtime_python）
GET  /models              config/system.yaml 的 engine/providers/model 回显
GET  /prompts/list        提示词模板列表（prompts/stage[1-7]_*.md）
GET  /prompts/get         读取模板正文（?name=xxx 或 /prompts/get/xxx）
POST /prompts/save        {name, content} → 备份旧版到 prompts/history/ 后写入
POST /stage/{n}/run       {from_stage?, only_stage?, stream?} → job_id（409=已有任务在跑）
GET  /stream/{job_id}     SSE：实时流式输出（token 级）
POST /stop                {job_id} → 中断：流式置 streamer.stop；非流式置 STOP_EVENTS
                          （orchestrator 在阶段边界轮询 should_stop()，退出码 4）
GET  /jobs/{id}           job 状态/结果
POST /approve             {stage, revoke?} → 审批/撤销
POST /reject              {stage, reason, dry_run?} → 打回（默认真执行）
POST /stage/skip          {stage, confirm:true, reason?} → 人工跳过该阶段（标记 done+已审批，
                          不改动产物；缺失产物在 message 中回报）
GET  /logs/tail           ?lines=200 → nf_api + orchestrator 标准输出尾部（失败排障用）
POST /refine/outline      {feedback, dry_run?} → 大纲精修
POST /refine/outline/node {node_id, feedback, dry_run?} → 逐节点 AI 精修
POST /refine/outline/undo 撤销上一次节点精修
POST /refine/chapter      {chapter, feedback, dry_run?} → 章节精修（改稿前自动备份）
GET  /chapters/history    ?n=3 → 第 3 章的版本列表（data/chapters/history/chNN_vM.md）
POST /chapters/restore    {n, version} → 回退到历史版本（回退前再存一版当前稿）
POST /stage/2/run-multi   {count} → 阶段2 多方案生成（2-5 份 draft）
GET  /outline/structure   结构化大纲视图（acts/nodes/plan/评分）
POST /outline/save        {content} → 保存整份大纲（格式校验+备份）
POST /outline/restore     {version} → 恢复历史版本
GET  /outline/history     版本列表（含评分摘要）
GET  /outline/diff        ?v1=&v2= → 结构化节点级 diff
GET  /outline/drafts      多方案 draft 列表
POST /outline/compose     {selections, act_source} → 拼合为最终 global.md
POST /outline/drafts/cleanup 清理临时 draft
GET  /outline/trend        迭代趋势：每轮指标序列 + 与上一版对比 + 收敛判定（确定性，零 token）
GET  /outline/advise       开工方向建议：按严重度排序的候选方案 + 可执行 next_step（确定性，零 token）
GET  /outline/segments     丙4 分段审阅：分段清单 + 每段正文 + 放行判据回显（读侧不设闸）
POST /outline/segments/set {id, approved} → 标记某段已读通过（写侧：GUI 双因子 + Agent 模式禁用）
GET  /sandbox/queue        沙盒审核队列：待审条目 + 状态统计 + 孤儿文件（确定性，零 token）
GET  /sandbox/file         ?path=<相对路径> → 只读预览沙盒产物正文（审核前必须看得见内容）
POST /sandbox/review       {path, action: approve|reject|reset, note?} → 变更沙盒审核状态
                           （只改状态库，不写不删沙盒文件，绝不碰 vault）
POST /snapshot            {label?} → 手动快照
POST /costs               GET 成本流水
GET  /costs/summary       按阶段/模型聚合
GET  /costs/streaming     当前 run 实时消耗 + 预算进度（GUI 成本页轮询）
POST /models/switch       {role, model} → 切换模型
GET  /models/cache        动态拉取的模型缓存（含手动添加的 _manual）
POST /models/add          {name} → 手动把一个模型名写进缓存（GUI“手动添加”用）
GET  /providers            服务商清单 + 内置预设 + 谁在用（不吐明文 Key）
POST /providers/save      {id, base_url, api_key_env, models?} → 新增/更新（GUI-only）
POST /providers/remove    {id} → 删除（GUI-only；在用则拒）
GET  /materials/reconcile 索引与实物对账（声称 vs 盘上实物，零 token 只读）
GET  /scraps/list         原始碎片：按簇分组 + 时间轴 + 前瞻备忘（确定性，零 LLM）
GET  /scraps/read         ?name= → 读取单个碎片正文
POST /scraps/save         {name, content} → 写前备份后保存碎片
POST /scraps/delete       {name, confirm:true} → 先快照再删除碎片（破坏性操作）
POST /scraps/promote      {card_name, card_type, points[], open_questions[], sources[]}
                          → 由 Python 落盘成 materials/raw/<名>_<类型>.md（覆盖前备份）
POST /auto_rewrite/run    {threshold?, max_rounds?, chapters?, dry_run?} → job_id
                          质量自评闭环：重写 quality<阈值 章节（dry_run 默认 true，防误改稿）
GET  /estimate            ?stage=4 / ?stages=1,2 / ?no_history=1 → token+费用预估（确定性，零 LLM）
GET  /proofread/report    校对报告（stage 5.5；schema 与 review_report 对齐，GUI 可复用审稿组件）
POST /proofread/run       {scope?, llm?, dry_run?, report?} → job_id（确定性+可选 LLM 语义校对）
POST /style/analyze       {source: reference|path|chapter, path?, n?, scope?, compare?}
                          → 文风特征；带 compare 时附带逐维度风格偏差
POST /book/split          {path, emit?} → 拆书/章节节奏（同步返回，落盘 data/state/book_pacing.json）
GET  /book/pacing         拆书节奏结果（供 GUI 画图）
POST /models/switch       {role, model} → 切换模型
POST /export/markdown     {per_vol?, book_name?, include_frontmatter?} → Markdown 分卷导出
POST /export/word         {book_name?} → Word 成品导出（复用 stage7 转换；不写进度）
POST /project/init        首次向导：初始化空工作区 + 写 project.yaml 基本信息（书名/类型/章数）
POST /project/create      {name, genre?, chapters?, style_notes?, archive_current?,
                           preset_applied?}
                           一键新建项目：归档当前 → 初始化空工作区 → 写 project.yaml；
                           preset_applied=true（向导已铺设出厂预设）→ 跳过归档/初始化，
                           只改写 project.yaml，保住刚铺的 materials/
GET  /about               版本 / 运行环境 / 路径（GUI“关于”弹窗数据）
GET  /config/style_notes  book.style_notes 读取（GUI 设置页签）
GET  /config/word_template Word 成品模板清单（templates/ 下 .dotx/.docx）+ 当前值
POST /config/word_template {template?|reset?} → 定向改写 book.word_template（件五 GUI 入口）

安全边界（本地自用）：默认 127.0.0.1；写操作只允许 POST 且 Content-Type=application/json；
除 /stage /refine /snapshot 外均即时执行。NF_API_ALLOW_FAKE=1 时 stage/refine 走
FakeClient（无 LLM 全链验收），生产模式禁用。

用法：
  .venv/Scripts/python.exe scripts/nf_api.py            # 端口 8765
  .venv/Scripts/python.exe scripts/nf_api.py --port 8901 --allow-fake
"""
import argparse
import json
import os
import queue
import re
import shutil
import threading
import time
import uuid
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))

# ---- 把 __main__ 别名为规范模块名 `nf_api` ----
# 为什么必须有这段：以 `python scripts/nf_api.py` 启动时，本文件的模块名是
# `__main__`；而 nf_api_domains/* 里的 `import nf_api as api` 会**再加载一份**，
# 于是进程里同时存在两个 nf_api：__main__（真正在处理请求的那个）与 nf_api
# （域模块看到的那个）。两边各有独立的 JOBS / CURRENT / ROOT 等模块级可变状态。
#
# 后果是**静默的**：从磁盘读文件的端点（/state、/costs/…）看起来一切正常，
# 只有依赖进程内状态的端点会坏 —— 例如 /jobs/{id} 永远 404（JOBS 是空字典），
# 前端轮询后台任务全部超时。这类 bug 只会在真机跑 HTTP 时暴露，
# 纯函数单测（直接 import nf_api）反而全绿，所以必须在源头掐掉。
#
# 惯用做法：把规范模块名指向自己，让后续 `import nf_api` 命中同一个模块对象。
if __name__ == "__main__":
    sys.modules.setdefault("nf_api", sys.modules["__main__"])

import yaml  # noqa: E402

from orchestrator import run as orch_run  # noqa: E402
from utils.progress_manager import ProgressManager  # noqa: E402
from utils.db import RunDB  # noqa: E402
from utils import agent_guard  # noqa: E402 (Agent 模式守卫：与 CLI 侧同一份判据)
from utils import lock_guard  # noqa: E402 (施工权裁决：与 orchestrator 同一份锁)
from utils.config_io import load_config_yaml  # noqa: E402 (严格 loader：重复键要报错)
from utils.llm_client import _load_env_file  # noqa: E402
# project.yaml 定向读写（模块级导入：do_GET/do_POST 多个分支共用，禁止在函数内裸 import）
from utils.project_config import get_project_config as pc_get_config  # noqa: E402
from utils.project_config import set_book_fields as pc_set_book  # noqa: E402
from utils.project_config import get_style_notes as pc_get_style_notes  # noqa: E402
import reject as reject_mod  # noqa: E402
import snapshot as snap_mod  # noqa: E402
import switch_book as sb_mod  # noqa: E402
# 审计日志（Agent 调用记录）
# 注：原 `from utils.file_io import append_text as nf_append_text` 已删 ——
# 审计落盘自 3c27769 起委托给 utils.agent_guard.log_audit（CLI 侧要写同一本台账），
# 这里再挂一个未使用的别名只会给质量门禁添一条 WARN。
# 校对 / 预估 / 拆书：模块级导入（绝不在 do_GET/do_POST 内写裸 import，
# 否则该名会被判定为整个函数的局部名，同函数其它分支一用就 UnboundLocalError）
import proofread as proofread_mod  # noqa: E402
import estimate_tokens as estimate_mod  # noqa: E402
import book_split as book_split_mod  # noqa: E402
# 活一 自由模式 / 活二 Word 导入（2026-10-13）：与上面同理模块级导入 ——
# do_POST 是一个巨型函数，在它内部裸 import 会让该名变成整个函数的局部名。
import import_docx as import_docx_mod  # noqa: E402
from utils.stage_select import parse_stages, preflight_lines  # noqa: E402
# 合法阶段号的唯一真源（含阶段 8）：审批/跳过/运行/打回四处共用这一份判据，
# 不再各写 `1 <= n <= 7`（用户实测“阶段8无法放行，代码打架”）。
from utils.stage_artifacts import VALID_STAGES as _VALID_STAGES  # noqa: E402
import refine_chapter as refine_ch_mod  # noqa: E402
from utils.verify_chapter import is_chapter_complete  # noqa: E402
# 模型准入登记处（白名单纪律的唯一实现点，2026-09-19 审查 S8 修复）
from utils import model_registry  # noqa: E402
# 模块级导入文件读写（勿在 do_GET/do_POST 内写 `import json` 这类裸导入：
# 函数内任意位置出现 `import json` 都会把 json 变成该函数的局部名，
# 导致同一函数内其它分支的 json.xxx 抛 UnboundLocalError —— 2026-09-14 修）
from utils.file_io import read_text as nf_read_text, write_text as nf_write_text  # noqa: E402

# ---- 域模块（P2 拆分）：实现从 nf_api.py 搬到 nf_api_domains/ ----
# 薄转发范式：do_GET/do_POST 的分支体只做 `self._send(*_dom(fn(self)))`，
# 业务实现住在域模块里。域模块通过 `import nf_api as api` 反向取模块级名
# （**不能** `from nf_api import ROOT` —— 那会把 ROOT 拷成死值，
#  导致 `--root` 与测试的临时项目根失效）。
#
# `_dom()` 是容错包装：域模块导入失败（老 workspace 未被 seedWorkspace 刷到
# 新包时）绝不能整站 500 —— 退化为可行动 500 而不是崩在 import 期。
try:
    from nf_api_domains import chapters as dom_chapters        # noqa: E402 (章节正文读写：编辑器后端)
    from nf_api_domains import ask as dom_ask              # noqa: E402 (Agent 提问通道)
    from nf_api_domains import briefing as dom_briefing    # noqa: E402 (写前问询台 2026-12-02)
    from nf_api_domains import qa as dom_qa                # noqa: E402 (写作讨论问答 2026-12-30)
    from nf_api_domains import canon_ledger as dom_canon_ledger  # noqa: E402 (写前裁定卡/事实台账 2026-12-30)
    from nf_api_domains import vault_tools as dom_vault_tools  # noqa: E402 (存量库整理 2026-12-05)
    from nf_api_domains import materials as dom_materials  # noqa: E402
    from nf_api_domains import misc as dom_misc            # noqa: E402
    from nf_api_domains import outline as dom_outline      # noqa: E402
    from nf_api_domains import post_misc as dom_post_misc  # noqa: E402
    from nf_api_domains import project as dom_project      # noqa: E402
    from nf_api_domains import dsh_diag as dom_dsh_diag   # noqa: E402 (DSH 三端诊断 2026-11-26)
    from nf_api_domains import refine as dom_refine        # noqa: E402
    from nf_api_domains import runtime as dom_runtime      # noqa: E402
    from nf_api_domains import run_control as dom_run_control  # noqa: E402 (运行控制：叫停/接管/插话)
    from nf_api_domains import config_write as dom_config_write  # noqa: E402 (引擎/供应商/风格笔记写入)
    from nf_api_domains import license_gate as dom_license_gate  # noqa: E402 (许可协议总闸 2026-11-18)
    from nf_api_domains import materials_write as dom_materials_write  # noqa: E402 (素材写侧)
    from nf_api_domains import scraps_write as dom_scraps_write  # noqa: E402 (碎片写侧：保存/删除/提升)
    from nf_api_domains import review_actions as dom_review_actions  # noqa: E402 (批注/决策/批量精修/自动重写)
    from nf_api_domains import sandbox as dom_sandbox      # noqa: E402
    from nf_api_domains import writeback as dom_writeback  # noqa: E402 (成品回写 2026-12-27)
    from nf_api_domains import setting_state as dom_setting_state  # noqa: E402
    from nf_api_domains import factory as dom_factory      # noqa: E402 (0.6.7 出厂/用户数据分治)
    from nf_api_domains import book_extract as dom_book_extract      # noqa: E402 (0.7.13 成书提炼：书 → 正典)
    from nf_api_domains import plan as dom_plan            # noqa: E402 (丙0 规划四态状态机)
    from nf_api_domains import segments as dom_segments    # noqa: E402 (丙4 分段审批读写)
    from nf_api_domains import discuss as dom_discuss      # noqa: E402 (讨论落地协议)
    from nf_api_domains import discuss_thread as dom_thread  # noqa: E402 (讨论件 2026-11-03)
    from nf_api_domains import critique as dom_critique    # noqa: E402 (批评账 2026-12-22)
    from nf_api_domains import chapter_records as dom_chapter_records  # noqa: E402 (章后记录 2026-12-22)
    from nf_api_domains import volume_health as dom_volume_health  # noqa: E402 (开卷前体检 2026-12-22)
    from nf_api_domains import rule_cards as dom_rule_cards  # noqa: E402 (世界规则卡 2026-12-22)
    from nf_api_domains import layered_cards as dom_layered_cards  # noqa: E402 (分层状态卡 2026-12-23)
    from nf_api_domains import chapter_check as dom_chapter_check  # noqa: E402 (章后检查 2026-12-23)
    from nf_api_domains import lookup_tools as dom_lookup     # noqa: E402 (资料工具 2026-11-03)
    from nf_api_domains import canon_qa as dom_canon_qa       # noqa: E402 (考据问答 2026-12-06)
    from nf_api_domains import rewrite_audit as dom_rw_audit  # noqa: E402 (改稿前后对比 2026-12-06)
    from nf_api_domains import punct_fix as dom_punct_fix     # noqa: E402 (成品标点修复 2026-12-06)
    from nf_api_domains import book_fields as dom_book_fields  # noqa: E402 (书名/题材/章数可改 2026-12-06)
    from nf_api_domains import semantic_review as dom_semrev  # noqa: E402 (语义审稿 2026-11-03)
    from nf_api_domains import stage5 as dom_stage5        # noqa: E402 (stage5 改稿裁定闸 2026-11-04)
    from nf_api_domains import products as dom_products    # noqa: E402 (产物闸：候选 → 作者批准 2026-11-11)
    from nf_api_domains import activity as dom_activity    # noqa: E402 (执行方进度：过程可见 2026-11-11)
    from nf_api_domains import benchmark as dom_bench      # noqa: E402 (判定正例集 2026-11-04)
    from nf_api_domains import onboarding as dom_onboarding   # noqa: E402 (新手序列引导 I-1)
    from nf_api_domains import rewrite_studio as dom_studio    # noqa: E402 (改写工作室 2026-11-03)
    from nf_api_domains import vault_dirs as dom_vdirs         # noqa: E402 (设定目录 2026-11-03)
    from nf_api_domains import vault_probe as dom_vprobe       # noqa: E402 (给 AI 的扫描证据 2026-11-03)
    from nf_api_domains import judge as dom_judge          # noqa: E402 (0.7.17 判定引擎：零 token)
    from nf_api_domains import metrics as dom_metrics      # noqa: E402 (R1/R2/R4/R5/R8：节级/指标/口径/轮次 2026-11-16)
    from nf_api_domains import selftest as dom_selftest    # noqa: E402 (自检：体检/试跑一章/验收收据 2026-11-24)
except Exception as _dom_err:                            # noqa: BLE001
    dom_selftest = None
    dom_chapters = None
    dom_metrics = None
    dom_materials = None
    dom_misc = None
    dom_outline = None
    dom_post_misc = None
    dom_project = None
    dom_qa = None
    dom_canon_ledger = None
    dom_runtime = None
    dom_sandbox = None
    dom_writeback = None
    dom_setting_state = None
    dom_refine = None
    dom_factory = None
    dom_book_extract = None
    dom_plan = None
    dom_segments = None
    dom_discuss = None
    dom_thread = None
    dom_critique = None
    dom_lookup = None
    dom_semrev = None
    dom_studio = None
    dom_vdirs = None
    dom_vprobe = None
    dom_judge = None
    print("[nf_api] 域模块加载失败（端点将返回可行动错误）: " + str(_dom_err))


def _dom(result):
    """把域模块返回的 (status, payload) 展开给 `self._send(*...)`。

    额外支持 STREAM_RESPONSES 哨兵：域模块自行接管响应（如 SSE），
    nf_api 不再调用 _send。
    """
    from nf_api_domains.contract import STREAM_RESPONSES
    status, payload = result
    if payload is STREAM_RESPONSES:
        return (status, {})          # 占位；实际响应已由域模块写完
    return status, payload


def norm_path(h):
    """把请求路径归一化为 **分发用的 p**：去 query、去尾部 `/`、空则 `/`。

    这个函数是“p 是怎么来的”的**唯一定义**：`do_GET` / `do_POST` 开头调它，
    域模块要解析子路径时也调它（域模块里另写一份 `split("?")[0].rstrip("/")`
    会静默漂移——日后归一化规则一改，就只有域模块里的那份是旧的）。
    """
    return h.path.split("?")[0].rstrip("/") or "/"


# ---- 许可协议总闸（2026-11-18）----
# 口径：**未确认许可协议（免责与知情声明）= 整个软件不可用**，不是"某个功能不可用"。
# 只放行三条：/health（探活）、/license（前端要知道为什么被锁）、/license/ack（签字）。
# 判据唯一实现在 utils/license.py；本文件只负责"接到入口上"，不复制规则。
# 为什么装在 HTTP 入口**之外**还装在 make_client：入口挡的是"用法"，
# make_client 挡的是"接线"（脚本/流水线/未来新端点），两处都要有，缺一必漏。
LICENSE_OPEN_GET = frozenset({"/health", "/license"})
LICENSE_OPEN_POST = frozenset({"/license/ack"})


def license_state():
    """当前许可状态（每次调用现读文件，不缓存 —— 同意动作要立刻生效）。"""
    from utils import license as _lic
    return _lic.state(ROOT)


def license_block_payload():
    """未确认时的统一拒文（HTTP 与 CLI 共用同一份说法）。"""
    from utils import license as _lic
    st = license_state()
    if st.get("stale"):
        msg = ("许可协议已更新（当前 v%s），需要重新确认后才能继续使用 —— "
               "旧记录已失效。打开桌面端会强制弹出，确认一次即可。"
               % _lic.LICENSE_VERSION)
    else:
        msg = _lic.refusal_message("使用界面、看稿改稿与跑流水线")
    return {"ok": False, "license_required": True, "error": msg, "license": st}


def _resolve_root():
    """解析 ROOT：优先 NF_ROOT 环境变量 → 打包态自动检测 → 源码树。"""
    env_root = os.environ.get("NF_ROOT")
    if env_root:
        # 必须 resolve()：NF_ROOT / --root 常给相对路径，不解析的话
        # ROOT 会随 CWD 漂移（/about 也会把相对路径当"项目根"暴露给界面）。
        return Path(env_root).resolve()
    computed = Path(__file__).resolve().parents[1]
    return computed


# **代码区**根：打包态 = resources/payload（只读），源码态 = 仓库根（与 ROOT 相同）。
# 与 ROOT 分开的理由：ROOT 可以被子进程用 --root 指到用户工作区，而代码区恒定。
# 目前只有一个消费者 —— `_set_root` 里 prompts/ 的兜底（见那里的注释）。
_CODE_ROOT = Path(__file__).resolve().parents[1]

def _set_root(path):
    """改写数据根，并**同步刷新所有派生路径常量**。

    为什么必须走函数、不能直接 `global ROOT; ROOT = ...`：
    `GLOBAL` / `HISTORY_DIR` 在模块加载期就固化了，只改 ROOT 会让它们继续
    指向旧项目 —— 这正是“`--root` 下静默读写另一个项目”的第二次登场
    （第一次是 `build_state()` 里写死相对的 `data/state/progress.json`）。
    **以后新增导出路径常量，必须在这里一并刷新**，否则又是一个静默错项目。
    """
    global ROOT, GLOBAL, HISTORY_DIR, PROMPTS_DIR, PROMPTS_HISTORY_DIR
    ROOT = Path(path).resolve()                 # 相对路径必须 resolve，否则 ROOT 随 CWD 漂移
    GLOBAL = str(ROOT / "data" / "outline" / "global.md")
    HISTORY_DIR = str(ROOT / "data" / "outline" / "history")
    # 提示词模板（2026-10-31，第四次踩同一个坑）：GUI 的编辑器（本模块）与流水线的
    # 模板加载器（utils/template_loader.py，**cwd 相对** `prompts/`）必须同源。
    #   · 源码态：ROOT == 仓库根 == cwd 的父级 → 两处本就相同；
    #   · 打包态：ROOT = --root workspace，cwd = workspace，而代码在 resources/payload。
    # 以 ROOT/prompts 为准（与 cwd 相对在两种形态下都对齐）；极端情形（老安装包
    # 的 workspace 里没有 prompts/）回落**代码区**那份，宁可读只读副本也不空目录 ——
    # 空目录会让“提示词”页签列出 0 个模板，比报错更难诊断。
    _p = ROOT / "prompts"
    if not _p.is_dir() and (_CODE_ROOT / "prompts").is_dir():
        _p = _CODE_ROOT / "prompts"
    PROMPTS_DIR = _p.resolve()
    PROMPTS_HISTORY_DIR = PROMPTS_DIR / "history"
    # switch_book 的三个常量（PROJECT_ROOT / DATA_DIR / BOOKS_DIR）在**导入时**
    # 按“脚本所在目录”固化。`--root` 指向别处时它们与 ROOT 分叉 →
    # `/project/list` 列出的是**另一个项目**的归档，而归档查看/删除按 ROOT 走 ——
    # 同一个“项目”页读到两份不同数据源（2026-10-06 真机验收时实测到）。
    # 与 GLOBAL/HISTORY_DIR 同理：凡由路径派生的常量，都在这里一并刷新。
    try:
        import switch_book as _sb
        _sb.PROJECT_ROOT = ROOT
        _sb.DATA_DIR = ROOT / "data"
        _sb.BOOKS_DIR = ROOT / "data" / "books"
    except Exception:                                  # noqa: BLE001
        pass        # 刷新失败不致命：归档相关端点自会按 ROOT 解析并报错

    # 配置族（2026-10-11 补，第三次踩同一坑）：project_config / config_io / cost_tracker
    # 也是**导入时按脚本位置**固化。漏刷的后果最阴 —— 不报错、返回 200，但内容是
    # 另一个项目的：
    #   `--root` 指向书档 B，`GET /state` 给 B 的阶段，`GET /config/*` 却给 **A** 的
    #   project.yaml（UI 上书名是 A、状态是 B；README 截图就这么把真实书名带出去过）；
    #   `/config/style_notes`、`/config/word_template` 的**写入**同样落到 A。
    # 三个都必须跟：常量只在模块里被读（无 `from ... import PROJECT_YAML` 值拷贝，
    # 已 grep 验证），刷模块属性即可生效。
    try:
        import utils.project_config as _pc
        _pc.ROOT = ROOT
        _pc.PROJECT_YAML = ROOT / "config" / "project.yaml"
        _pc.BACKUP_DIR = ROOT / "config" / "history"
    except Exception:                                  # noqa: BLE001
        pass
    try:
        import utils.config_io as _cio
        _cio.ROOT = ROOT        # load_config_yaml 的兜底根（CWD 不在时用它）
    except Exception:                                  # noqa: BLE001
        pass
    try:
        import utils.cost_tracker as _ct
        _ct.CUSTOM_RATES_PATH = ROOT / "data" / "state" / "cost_rates.json"
    except Exception:                                  # noqa: BLE001
        pass
    try:
        # obsidian 配置读取有缓存，且其相对路径带 CWD→config_io.ROOT 兜底
        # （见 setting_schema._read_yaml_config）—— 根一变缓存即作废。
        # 不清的话 `--root` 启动后仍用导入期读到的那份（可能来自 CWD）。
        from utils.setting_schema import reset_obsidian_config_cache
        reset_obsidian_config_cache()
    except Exception:                                  # noqa: BLE001
        pass


_set_root(_resolve_root())

# 不再 chdir：安装态时代码目录不可写；所有路径走绝对路径拼接。
# ⚠️ 下面这些是 ROOT 的派生值（由 _set_root 统一赋值），不要在别处直接改 ROOT。

# ---- Agent 审计日志 ----
AUDIT_LOG_PATH = "data/state/agent_audit.jsonl"

def _log_audit(path, method="POST", status=200, source="gui", detail=""):
    """记录 API 调用审计日志（Agent 调用时 source=agent）。

    实现委托给 `utils.agent_guard.log_audit`（**同一份格式与落盘路径**）——
    CLI 侧的审批守卫（approve.py / reject.py）也要写同一本台账，
    两处各写一份必然漂移（本项目在“判据写两遍”上栽过多次）。
    """
    agent_guard.log_audit(path, method=method, status=status, source=source,
                          detail=detail, root=ROOT)

JOB_TTL = 50           # 内存保留的最近 job 数
LOCK = threading.Lock()
JOBS = {}              # job_id -> dict
JOBS_ORDER = []
CURRENT = {"id": None}
ALLOW_FAKE = os.environ.get("NF_API_ALLOW_FAKE") == "1"

# ---- 停止标志（非流式 job）----
STOP_EVENTS = {}  # job_id -> threading.Event（set 表示请求停止）
STOP_LOCK = threading.Lock()


def should_stop(job_id=None):
    """检查是否有停止请求。返回 True/False。

    job_id 为 None 时检查“当前在跑的 job”（CURRENT["id"]），
    这样 orchestrator 无需自己持有 job_id —— 它是被 API 的 worker 线程调用的。

    停止是**协作式**的：orchestrator 在每个阶段开始前轮询此函数，
    置位后不会再启动新阶段（正在跑的 LLM 子会话无法中途打断）。
    """
    if job_id is None:
        job_id = CURRENT["id"]
    if not job_id:
        return False
    with STOP_LOCK:
        ev = STOP_EVENTS.get(job_id)
    return ev is not None and ev.is_set()


def clear_stop(job_id=None):
    """清除停止标志（job 结束时调用，避免 STOP_EVENTS 无界增长）。"""
    if job_id is None:
        job_id = CURRENT["id"]
    if not job_id:
        return
    with STOP_LOCK:
        STOP_EVENTS.pop(job_id, None)

# ---- 流式输出支持 ----
# job_id -> {"queue": Queue, "stop": Event, "text": []}
STREAMERS = {}
STREAMERS_LOCK = threading.Lock()


#: 确定**要调用模型**的 POST 端点（engine: self 下必然失败的那批）。
#: 2026-11-04（试跑第 19/21 条）：作者为了避开 hermes 卡死切成了 self，
#: 于是“AI 修订 / 提交精修 / 逐句候选 / 语义审稿”全废，而报错是开发者视角的。
#: 只收**确实要模型**的：`/stage/N/run` 不在此列（self 下它本该出任务书，
#: 那条分支在 orchestrator 里，不是失败）。
NEEDS_MODEL_ENDPOINTS = frozenset({
    # 2026-11-08（0.9.1 验收第 9 条）：`/refine/outline` **不再**在这里 ——
    # self 模式下它改走“出任务书”（refine.py 的 build_self_refine_task），
    # 否则作者想“让外部 agent 改大纲”就永远只能得到一句“用不了”。
    "/refine/outline/node",     # 逐节点精修（仍要模型：没有任务书路径）
    # 2026-11-08（0.9.1 验收第 9 条同族）：“提精修”改走按钮级派单（出任务书 + 草稿），
    # 不再前置拒绝 —— 否则作者想“让外部 agent 精修一章”就永远只能得到一句“用不了”。
    "/refine/paragraph",        # 段落级定点重写
    "/chapters/rewrite",        # 整章重写
    "/auto_rewrite/run",        # 低分章自动重写
    "/judge/feelings/propose",  # 第三条证据：模型出候选
    "/outline/field/candidates",# 定向改写候选
    "/outline/sample/candidates",  # 章级写作方向样例（2026-11-05）
    "/outline/variants/generate",  # 开局方案 / 故事走向（2026-11-05）
    "/review/semantic",         # 语义审稿
    # 2026-11-08（0.9.1 验收第 13 条）：下面两条此前漏登记，作者在 self 下点
    # “运行审查”得到的是**静默失败** —— 请求进了 job 创建，`_client_for_env`
    # 抛 RuntimeError 被兜底成 500/无提示，界面上既没有报告也没有人话。
    # 与其它“要模型”的按钮同族，必须在这里前置拦下并说清楚。
    "/review/run",              # 章节审查（reviewer 模型逐章找缺陷）
    "/chapter_check/run",       # 章后检查（卡 4，单轮 checker 模型；2026-12-23 接线）
    # 成品回写（2026-12-27）：起批出清单 / 放行按模板生成草稿都要调模型。
    "/writeback/create",
    "/writeback/release",
    # 写作讨论问答（2026-12-30，问卷 1230 D3=B）：AI 出题 / 重摆一题都要调模型，
    # 没有 self 分支 → 在本清单里前置拒（self 下给人话，不 500）。
    "/qa/generate",
    "/qa/repose",
    "/batch_refine/run",        # 批量精修（polisher 模型按决策改稿）
    # 讨论 AI 轮（2026-11-16，C13）：**不在**本清单。
    # 它在 self 下有自己的分支（出任务书 → 执行方写产物 → 再点一次收编），
    # 与 `/refine/outline`、`/refine/paragraph` 同族。曾把它登记在这里，
    # 于是 self 引擎下 GUI 点“让 AI 说这一轮”被入口直接 400 掉，
    # 任务书那条路永远走不到 —— 用例只直调 handler，所以没变红。
    # 教训：清单里放"要模型"的端点，前提是它**没有**自己的 self 分支。
})


def needs_model_endpoint(path):
    """该端点是否确定要模型（供 do_POST 前置拒绝用）。"""
    return str(path or "") in NEEDS_MODEL_ENDPOINTS


def _client_for_env(cfg, role):
    """真实模式 → make_client；测试模式（--allow-fake/NF_API_ALLOW_FAKE）→ FakeClient。"""
    if ALLOW_FAKE:
        from utils.fake_client import FakeClient
        return FakeClient()
    from utils.llm_client import make_client
    return make_client(cfg, role)


def _client_or_none_for_self(cfg, role="default"):
    """self 引擎下返回 None —— 那条路径只出任务书，不碰模型。

    2026-11-04（试跑第 19 条）：`/stage/N/run` 此前在这里构造客户端，self 下直接
    RuntimeError 冒到端点 = 500（界面上就是“点了没反应/失败”）。而 self 的正确行为
    是出任务书，`orchestrator.run()` 的 self 分支**根本不使用** client 参数。
    其它要模型的路径仍走 `_client_for_env`（入口已前置拦下并给人话）。
    """
    from utils.engine import resolve_engine
    if resolve_engine(cfg) == "self":
        return None
    return _client_for_env(cfg, role)


# ---- Obsidian vault 联动（kb 端点共用） ----

def _kb_vault_path():
    """读取配置的 vault 路径。未配置时为 None（调用方须先过 _vault_ready）。

    延迟导入 obsidian_bridge：它读 config/system.yaml，而 nf_api 的 import 期
    ROOT 可能尚未按 --root 重设（测试用临时项目根），延迟到调用时才解析。
    """
    from obsidian_bridge import get_vault_path, is_vault_configured
    return get_vault_path() if is_vault_configured() else None


def _run_lock_path():
    """运行锁的绝对路径（**调用时取值**，不在模块级固化）。

    纪律同 `_vault_path`：`--root` 可能在 import 之后才生效，模块级常量会永久
    指错目录 —— 那会让"锁"看着装了、实际判的是另一个文件。
    """
    return ROOT / "data" / "state" / "run.lock"


def _vault_ready(handler):
    """vault 未配置时回 400 可行动提示并返回 False（调用方直接 return）。"""
    from obsidian_bridge import is_vault_configured
    if is_vault_configured():
        return True
    handler._send(400, {"ok": False, "error":
                        "未配置 Obsidian vault 路径（config/system.yaml 的 "
                        "obsidian.vault_path）。该功能需指向你自己的 Obsidian 知识库目录；"
                        "不使用知识库联动可忽略此端点。"})
    return False


def _wrap_client_for_streaming(client, job_id):
    """包装客户端：把 run_task / run_task_stream 的 token 推进 SSE 队列。

    Hermes 引擎自 2026-10-01 起为真流式（stream-json 的 text 事件逐段回放，
    stop_flag 可直接杀子进程）；无 run_task_stream 的客户端才走整块回放兜底。
    支持 pause/resume：通过 streamer["pause"] 事件控制。

    ## 为什么**两个方法都要包**（2026-10-27）

    原先只替换了 `client.run_task`，而 stage4 的 `_run_task_safe` 会优先调用
    `client.run_task_stream` —— 于是“流式运行”在最长的那一站（写作）反而
    绕过了包装器：SSE 队列里一个 token 都没有。用户原话“点了流式运行，连写到
    哪里都看不到”。这里把 `run_task_stream` 也包上，并**串联**调用方自己的
    on_piece/stop_flag（stage4 的进度与停止不能因为要推 SSE 就丢掉）。
    """
    orig_run_task = client.run_task
    orig_run_task_stream = getattr(client, "run_task_stream", None)

    streamer = STREAMERS.get(job_id)
    if not streamer:
        return client

    q = streamer["queue"]
    stop = streamer["stop"]

    def _push(piece):
        # 检查暂停
        pause = streamer.get("pause")
        if pause and pause.is_set():
            # 等待恢复或停止
            while pause.is_set() and not stop.is_set():
                time.sleep(0.2)
            if stop.is_set():
                return
        try:
            q.put_nowait({"type": "token", "text": piece})
        except queue.Full:
            pass

    def _emit_done(result):
        status = ("stopped" if (stop.is_set() and result.get("stopped"))
                  else ("ok" if result.get("exit_code") == 0 else "error"))
        try:
            q.put_nowait({
                "type": "done",
                "exit_code": result.get("exit_code", -1),
                "status": status,
                "model": result.get("model", ""),
                "cost_yuan": result.get("cost_yuan", 0),
            })
        except queue.Full:
            pass

    def wrapped_run_task(*args, **kwargs):
        user_on_piece = kwargs.pop("on_piece", None)

        def on_piece(piece):
            if piece:
                _push(piece)
            if user_on_piece:
                try:
                    user_on_piece(piece)
                except Exception:                       # noqa: BLE001
                    pass

        if orig_run_task_stream:
            result = orig_run_task_stream(
                *args, **kwargs,
                on_piece=on_piece,
                stop_flag=stop.is_set,
            )
        else:
            # 无流式实现的客户端：整块回放兜底
            result = orig_run_task(*args, **kwargs)
            if result.get("exit_code") == 0 and result.get("stdout_tail"):
                for ch in result["stdout_tail"]:
                    on_piece(ch)
        # done 由 start_job 在**整个 job**结束时推一次；这里只记最后一次调用结果
        streamer["last_result"] = result
        return result

    def wrapped_run_task_stream(task_file, on_piece=None, stop_flag=None, **kwargs):
        """stage4 走的那条路：既要推 SSE，也要保留它自己的进度/停止回调。"""
        if orig_run_task_stream is None:
            # 远端实现没有流式：退化为整块调用，保持签名兼容。
            result = orig_run_task(task_file, **kwargs)
            if on_piece:
                try:
                    on_piece("")
                except Exception:                       # noqa: BLE001
                    pass
            streamer["last_result"] = result
            return result

        def _on_piece(piece):
            if piece:
                _push(piece)
            if on_piece:
                try:
                    on_piece(piece)
                except Exception:                       # noqa: BLE001
                    pass

        def _stop():
            try:
                if stop_flag and stop_flag():
                    return True
            except Exception:                           # noqa: BLE001
                pass
            return stop.is_set()

        result = orig_run_task_stream(task_file, _on_piece, _stop, **kwargs)
        streamer["last_result"] = result
        return result

    client.run_task = wrapped_run_task
    if orig_run_task_stream is not None:
        client.run_task_stream = wrapped_run_task_stream
    return client


def _snapshot_state():
    try:
        return snap_mod.snapshot  # 引用即可（真正快照在 job 内执行）
    except Exception:
        return None


# ---- 提示词模板（prompts/）读写 ----
# 白名单：仅允许 prompts/ 下的一级文件 stage[1-7]_*.md
#
# ⚠️ `PROMPTS_DIR` / `PROMPTS_HISTORY_DIR` 由 `_set_root()` **派生并刷新**
# （见那里的 `global` 列表），此处刻意不再二次赋值 —— 硬赋值会把 `--root`
# 的结果覆盖回去。2026-10-31 修的真实缺陷：
#   打包态 nf_api 以 `--root <workspace>` 启动、且 cwd=workspace，
#   而 `load_template()` 读的是 **cwd 相对**的 `prompts/`（= workspace/prompts）。
#   旧代码这里写死 `ROOT/prompts`（ROOT 在 import 期= resources/payload）→
#   **GUI 里保存的提示词写进 payload，流水线读的却是 workspace**：
#   界面说“下次运行生效”，实际永远不生效；随包升级又把 workspace 那份覆盖回去。
#   同一个功能读一套、写另一套 = 本仓最忌的静默失败。
PROMPT_NAME_RE = re.compile(r'^stage[1-7]_.*\.md$')
PROMPT_MAX_BYTES = 1024 * 1024          # 单文件 1MB 上限
PROMPT_HISTORY_KEEP = 50                # 每个模板保留的备份份数
STAGE_LABELS = {1: "素材归并", 2: "整体大纲", 3: "逐章大纲", 4: "逐章写作",
                5: "逻辑检查", 6: "润色", 7: "Word 成品"}


def prompt_name_ok(name):
    """校验模板文件名是否在白名单内（禁止路径遍历与子目录）。

    返回规范化后的文件名，不合法返回 None。
    """
    if not name or not isinstance(name, str):
        return None
    n = unquote(name.strip()).replace("\\", "/")
    if "/" in n or ".." in n or n in (".", ""):
        return None
    if not PROMPT_NAME_RE.match(n):
        return None
    return n


def prompt_path(name):
    """解析为 prompts/ 下的绝对路径；越界返回 None。"""
    n = prompt_name_ok(name)
    if not n:
        return None
    p = (PROMPTS_DIR / n).resolve()
    if p.parent != PROMPTS_DIR or not p.is_file():
        return None
    return p


def prompt_stage(name):
    m = re.match(r'^stage([1-7])_', name or "")
    return int(m.group(1)) if m else 0


def list_prompts():
    PROMPTS_DIR.mkdir(parents=True, exist_ok=True)
    items = []
    for p in sorted(PROMPTS_DIR.glob("*.md")):
        if not PROMPT_NAME_RE.match(p.name):
            continue
        try:
            st = p.stat()
        except OSError:
            continue
        items.append({
            "name": p.name,
            "stage": prompt_stage(p.name),
            "stage_name": STAGE_LABELS.get(prompt_stage(p.name), ""),
            "size": st.st_size,
            "modified": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(st.st_mtime)),
            "backups": len(list_prompt_backups(p.name)),
        })
    return items


def list_prompt_backups(name):
    """该模板的历史备份（旧→新）。"""
    n = prompt_name_ok(name)
    if not n or not PROMPTS_HISTORY_DIR.is_dir():
        return []
    stem = n[:-3]
    return sorted(PROMPTS_HISTORY_DIR.glob(stem + "_*.md"))


def trim_prompt_backups(name):
    """只保留最近 PROMPT_HISTORY_KEEP 份备份。"""
    olds = list_prompt_backups(name)
    for p in olds[:-PROMPT_HISTORY_KEEP]:
        try:
            p.unlink()
        except OSError:
            pass


def save_prompt(name, content):
    """写入模板：先备份旧版到 prompts/history/。返回 (ok, 信息)。"""
    n = prompt_name_ok(name)
    if not n:
        return False, "文件名不在白名单（须匹配 prompts/stage[1-7]_*.md）"
    if content is None or not isinstance(content, str):
        return False, "content 必须为字符串"
    data = content.encode("utf-8")
    if len(data) > PROMPT_MAX_BYTES:
        return False, "内容超过 1MB 上限"
    # 空模板 = 该阶段收到空提示词 → 直接跑出废稿。宁可这里拒绝。
    # （刻意不做"语义校验"：提示词是用户的地盘，判断写得对不对不是代码的事。）
    if not content.strip():
        return False, "内容为空 —— 保存后该阶段会收到空提示词，产出无法使用"

    PROMPTS_DIR.mkdir(parents=True, exist_ok=True)
    target = (PROMPTS_DIR / n).resolve()
    if target.parent != PROMPTS_DIR:
        return False, "路径越界"

    backup = ""
    eol = "\n"
    if target.is_file():
        raw = target.read_bytes()
        eol = "\r\n" if b"\r\n" in raw else "\n"
        PROMPTS_HISTORY_DIR.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d_%H%M%S")
        bak = PROMPTS_HISTORY_DIR / (n[:-3] + "_" + stamp + ".md")
        suffix = 1
        while bak.exists():
            bak = PROMPTS_HISTORY_DIR / (n[:-3] + "_" + stamp + "_" + str(suffix) + ".md")
            suffix += 1
        try:
            bak.write_bytes(target.read_bytes())
            backup = str(bak.relative_to(ROOT))
            trim_prompt_backups(n)
        except OSError as e:
            return False, "备份失败: " + str(e)
    # 统一换行后按原文件风格回填（LF/CRLF），避免保存一次就整文件 diff
    text = content.replace("\r\n", "\n").replace("\r", "\n")
    if eol == "\r\n":
        text = text.replace("\n", "\r\n")
    try:
        with open(target, "w", encoding="utf-8", newline="") as f:
            f.write(text)
    except OSError as e:
        return False, "写入失败: " + str(e)
    return True, {"name": n, "size": len(text.encode("utf-8")), "backup": backup}


def load_all():
    """读 (cfg, proj)。**严格 loader**（重复键/格式错误 → ConfigError 带行号）。

    旧实现是裸 `yaml.safe_load`：system.yaml 的重复键会静默取后值 ——
    而止烧阈值（budget.token_limit.*）就住在这个文件里，静默覆盖 = 闸门形同虚设。

    ⚠️ 2026-12-02：**永远返回 dict，绝不返回 None**。
    `yaml.safe_load` 对**空文件**返回 None，于是 `cfg.get(...)` 全线 AttributeError。
    实测爆炸点：`build_streaming_cost()` 的 `cfg.get("budget")` → 成本页 500
    （界面审计抓到：新建工作区只要 config/system.yaml 是空的，成本页就红）。
    修在这里而不是给 10 个调用点各加 `or {}` —— 那是治症状：
    `load_all()` 的契约本来就是"给你两份配置"，返回 None 是它违约。
    """
    _load_env_file()
    sys_yaml = ROOT / "config" / "system.yaml"
    proj_yaml = ROOT / "config" / "project.yaml"
    # Retry up to 3 times with delay (handles race with seedWorkspace on slow disks)
    for attempt in range(3):
        try:
            cfg = load_config_yaml(sys_yaml)
            proj = load_config_yaml(proj_yaml)
            # 空文件 → yaml 返回 None → 统一成空 dict（见上面的说明）
            return (cfg if isinstance(cfg, dict) else {}), \
                   (proj if isinstance(proj, dict) else {})
        except FileNotFoundError:
            if attempt < 2:
                import time
                time.sleep(0.2)
            else:
                raise


# ---------------------------------------------------------------- 原始碎片（GUI）

SCRAPS_DIR_DEFAULT = "materials/original_scraps"
RAW_DIR = "materials/raw"
CARD_KINDS = {"角色卡": "角色", "场景卡": "场景", "概念卡": "概念",
              "组织卡": "组织", "物品卡": "物品"}


def scraps_dir_path():
    """碎片目录（config/project.yaml 的 materials.scraps_dir，默认 materials/original_scraps）。"""
    try:
        _, proj = load_all()
        d = (proj.get("materials") or {}).get("scraps_dir") or SCRAPS_DIR_DEFAULT
    except Exception:
        d = SCRAPS_DIR_DEFAULT
    p = Path(d)
    return p if p.is_absolute() else (ROOT / p)


def _safe_member(name):
    """校验文件名（禁止路径穿越）。返回 (ok, name or error)。"""
    n = (name or "").strip()
    if not n or "/" in n or "\\" in n or ".." in n or n in (".", ".."):
        return False, "非法文件名: %r" % name
    return True, n


def _backup_copy(target, backup_root):
    """覆盖写前备份。返回备份相对路径或 None。"""
    target = Path(target)
    if not target.exists():
        return None
    try:
        backup_root = Path(backup_root)
        backup_root.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d_%H%M%S")
        bak = backup_root / ("%s_%s%s" % (target.stem, stamp, target.suffix))
        n = 1
        while bak.exists():
            bak = backup_root / ("%s_%s_%d%s" % (target.stem, stamp, n, target.suffix))
            n += 1
        bak.write_bytes(target.read_bytes())
        return str(bak.relative_to(ROOT)).replace("\\", "/")
    except Exception as e:      # noqa: BLE001
        print("[nf_api] 备份失败: " + str(e))
        return None


def _point_line(p):
    """把信息点渲染成一行（兼容字符串与结构化 dict）。"""
    if isinstance(p, str):
        return p.strip()
    content = str(p.get("content") or "").strip()
    tags = []
    if p.get("ts"):
        tags.append(str(p["ts"]))
    if p.get("cluster"):
        tags.append(str(p["cluster"]))
    if p.get("confidence") == "low":
        tags.append("低置信")
    return content + ("（%s）" % "｜".join(tags) if tags else "")


def build_card_markdown(card_name, card_type, points, open_questions=(),
                        sources=(), book_name=""):
    """生成素材卡 Markdown（与 materials/raw 既有卡片风格一致）。"""
    kind = CARD_KINDS.get(card_type, "条目")
    out = ["# %s：%s" % (kind, card_name), ""]
    out.append("> 来源：原始碎片提炼（materials/original_scraps/，用户私人碎片，自由命名）")
    out.append("> 用途：《%s》素材。下列信息点提炼自用户原始碎片；"
               "【待定区】为作者尚未确定的事，不得当作正典约束引用。"
               % (book_name or "未命名"))
    out.append("")
    out.append("## 信息点")
    out.append("")
    body = [_point_line(p) for p in (points or [])]
    body = [b for b in body if b]
    out.extend(["- " + b for b in body] or ["- （无）"])
    out.append("")
    if open_questions:
        out.append("## 待定区（来源碎片中尚未确定，禁止当作正典）")
        out.append("")
        out.extend(["- " + str(q).strip() for q in open_questions if str(q).strip()])
        out.append("")
    out.append("## 来源溯源")
    out.append("")
    src = [s for s in (sources or []) if s]
    if src:
        out.extend(["- 碎片：%s" % s for s in src])
    else:
        out.append("- （未记录来源碎片，建议在 GUI 里勾选后重新提炼）")
    out.append("")
    return "\n".join(out)


def promote_to_card(card_name, card_type, points, open_questions=(), sources=(),
                    book_name="", overwrite=True):
    """把信息点落盘成 materials/raw/<名>_<类型>.md。返回 (rel_path, backup_rel)。

    模型写不了 materials/（llm_client 白名单只有 data/**），所以卡片一律由 Python 写。
    """
    ok, err = _safe_member(card_name)
    if not ok:
        raise ValueError(err)
    stem = Path(card_name).stem
    if card_type not in CARD_KINDS:
        raise ValueError("未知卡片类型: %r（可选 %s）"
                         % (card_type, "、".join(CARD_KINDS)))
    suffix = "_" + card_type
    if stem.endswith(suffix):
        stem = stem[:-len(suffix)]
    display = stem or card_name          # 标题只用名字，类型单独展示
    file_stem = stem + suffix
    target = ROOT / RAW_DIR / (file_stem + ".md")
    if target.exists() and not overwrite:
        raise FileExistsError("卡片已存在: %s" % file_stem)
    backup = _backup_copy(target, ROOT / RAW_DIR / "_backup")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(build_card_markdown(display, card_type, points, open_questions,
                                         sources, book_name), encoding="utf-8")
    return str(target.relative_to(ROOT)).replace("\\", "/"), backup


def stage_status(progress, n, total_chapters=None):
    """单个阶段的公开状态（/state 的 stages[] 元素）。

    ## 为什么带章级字段（2026-10-26，用户“永恒 29%”）

    前端 `progressPct` 早就写了“running 阶段按 chapters_done / total_chapters
    细分”的逻辑，但**后端从来没返回过这两个键** —— 于是 `s.chapters_done`
    恒 `undefined` → running 阶段对进度的贡献恒为 0。7 个阶段里前 2 个 done 时
    进度 = 2/7 = 28.6% → 界面四舍五入成 **29%**，此后整个 stage4（几十分钟）
    数字一动不 动。用户原话：“我受不了那个永恒的 29%”。

    修法不是改前端公式（公式本来是对的），而是把它要的数据给它。
    `completed_chapters` 是 stage4/5/6 已有的真相（ProgressManager 维护）；
    `current_chapter` 由 stage4 每章开始时写入，用来回答“现在写到第几章”。
    """
    st = progress.data.get("stages", {}).get(str(n), {})
    # 章级进度的第二来源：**盘上的产物文件数**。
    # 为什么不能只信 progress：阶段 5/6 根本不写 completed_chapters（它们只写
    # review_status / polish 报告），阶段 3 也不写 —— 光看进度键的话这三个阶段
    # 的 chapters_done 恒 0，前端又退化成"数字不动"。
    # 盘上事实在“哪一层已写完”这件事上比进度标记更准：checked/ 里存在的
    # 就是检查完了的章。取两者较大值（断点续跑可能已落盘但标记还没补）。
    _stage_dir = {
        3: "data/outline/chapters",
        4: "data/chapters/raw",
        5: "data/chapters/checked",
        6: "data/chapters/refined",
    }.get(n)
    _from_disk = 0
    if _stage_dir:
        _p = ROOT / _stage_dir
        if _p.is_dir():
            try:
                _from_disk = sum(1 for f in _p.iterdir()
                                 if f.is_file() and f.suffix.lower() == ".md")
            except OSError:
                _from_disk = 0
    _marker_done = len(st.get("completed_chapters") or [])
    # 单章重写（GUI“重写本章”）：分母**不是全书章数**，而是这一章。
    # 否则“重写第 5 章”在 10 章的书里恒显示 9/10 → 整体 99% 卡住不动
    # （用户原话：“重写中，已写1字，但是进度99%……卡了很久”）。
    _rewrite_ch = st.get("rewrite_chapter")
    _is_rewrite = isinstance(_rewrite_ch, int) and _rewrite_ch > 0
    if _is_rewrite:
        _rp = ROOT / "data" / "chapters" / "raw" / ("%02d.md" % _rewrite_ch)
        _rewrite_done = 1 if _rp.exists() else 0
    out = {
        "stage": n,
        "status": st.get("status", "pending"),
        "approved": st.get("approved"),
        "rejected": st.get("rejected"),
        "rejected_at": st.get("rejected_at"),
        # 章级进度：前端据此把 running 阶段画成连续进度，而不是卡死在阶段计数上
        "chapters_done": (_rewrite_done if _is_rewrite
                          else max(_marker_done, _from_disk)),
        "total_chapters": (1 if _is_rewrite else int(total_chapters or 0)),
    }
    if _is_rewrite:
        out["rewrite_chapter"] = _rewrite_ch
    # “正在写第 N 章”（stage4 每章开头写；阶段结束后应清掉，否则会显示成僵值）
    cur_ch = st.get("current_chapter")
    if isinstance(cur_ch, int) and cur_ch > 0:
        out["current_chapter"] = cur_ch
        # 流式写作的实时字数（2026-10-26）：没有它，界面只能说"正在写第 6 章"，
        # 说不出"已经写了多少"——用户分不清是在推进还是卡住。
        cur_chars = st.get("current_chars")
        if isinstance(cur_chars, int) and cur_chars > 0:
            out["current_chars"] = cur_chars
    # 段群级进度（2026-10-27，加强模式）：用户看到“已写 1 字”时分不清是刚起步
    # 还是卡死。给出“第 g/G 群 · 本群 X/Y 字”+“最后更新时间”，界面才有真话可说。
    for _k in ("current_group", "total_groups", "current_group_quota",
               "current_group_words", "current_group_bytes", "current_text_chars"):
        _v = st.get(_k)
        if isinstance(_v, int) and _v > 0:
            out[_k] = _v
    if isinstance(st.get("current_chars_source"), str) and st["current_chars_source"]:
        out["current_chars_source"] = st["current_chars_source"]
    if isinstance(st.get("current_chars_at"), str) and st["current_chars_at"]:
        out["current_chars_at"] = st["current_chars_at"]
    done = st.get("completed_chapters") or []
    if done:
        out["last_chapter_done"] = max(done)
    # “这个阶段已经跑了多久”—— 前端用它替代一个假百分比（见 stageElapsedText）
    if st.get("started_at"):
        out["started_at"] = st["started_at"]
    if st.get("finished_at"):
        out["finished_at"] = st["finished_at"]
    if "skipped" in st:
        out["skipped"] = st["skipped"]
    if st.get("skip_reason"):
        out["skip_reason"] = st["skip_reason"]
    if "needs_rewrite" in st:
        out["needs_rewrite"] = st["needs_rewrite"]
    # 不合格章（2026-11-02，清单第 5 条）：确定性判据不过（字数/占位符/退化/标点）。
    # 它不是 needs_rewrite（那个是"自评低、还没到烧钱重写"），界面要分开说。
    if st.get("invalid"):
        out["invalid"] = st["invalid"]
    # 中断时留下的半截（清单第 3 条）：章号 → 残稿路径/字数，界面据此提示"去残稿看看"
    if st.get("partial"):
        out["partial"] = st["partial"]
    # 按范围完成 = 部分完成（2026-11-03 作者拍板）：界面要能说"还有哪几章没写"，
    # 否则用户看到状态不是"完成"却不知道差什么。
    if st.get("chapters_left"):
        out["chapters_left"] = st["chapters_left"]
    if st.get("partial_scope"):
        out["partial_scope"] = st["partial_scope"]
    # 段群进度进账（2026-11-03）：{章号: {done, total, words}} —— 加强模式逐群落盘，
    # 拼装前这些字在盘上、却不在任何界面里，用户以为"这章没写"。
    if st.get("parts"):
        out["parts"] = st["parts"]
    # 输入量偏大（2026-11-29）：{章号: {est_tokens, median, ratio}} —— stage4 在
    # **发请求之前**量出来的“这一章为什么特别贵”。不透出的话，后端量了、也落了盘，
    # 界面上一个字都没有（作者不看日志）。措辞由前端翻成人话。
    if st.get("input_warn"):
        out["input_warn"] = st["input_warn"]
    # 字数缩水（清单第 7 条）：章号 → {before, after, ratio}，界面标出来
    if st.get("shrink"):
        out["shrink"] = st["shrink"]
    if "auto_rewritten" in st:
        out["auto_rewritten"] = st["auto_rewritten"]
    # 失败原因（2026-11-24）：progress.json 的 stages[].error 一直存在，但 /state
    # 从来不透出 —— 界面上一次失败最后只剩 latest_job.result 那句 "exit=1"，
    # 用户看到红条却不知道为什么，只能去翻日志。容量闸门、审稿门、模型不可用、
    # 阶段超时都写在这个字段里。截断到 800 字：够看清一句原因，不把整段 traceback
    # 灌进每次 2.5 秒一次的轮询响应。
    if st.get("error"):
        out["error"] = str(st["error"])[:800]
    return out


def runtime_form():
    """执行形态自报（2026-10-17 指引层修复）。

    'source' = 源码树（ROOT 下有 .git/.venv）；'installed' = 安装态工作区。
    外部 Agent 据此选通道与解释器 —— 13 次试跑全死在“拿宿主裸 python 跑安装态
    工作区”上，判据此前只写在技能卡里，没有可编程出口。
    """
    return "source" if ((ROOT / ".git").exists() or (ROOT / ".venv").exists()) \
        else "installed"


def _chapter_target_words(cfg):
    """单章字数区间（整数二元组，读坏了一律回落出厂 [4000, 7200]）。

    只在 /state 里给前端当“本章进度”的分母，不参与写作判定 —— 写作侧的真源
    仍是 config 的 chapter.target_words（stage4 自己读）。
    """
    try:
        tw = (cfg or {}).get("chapter", {}).get("target_words") or [4000, 7200]
        return [int(tw[0]), int(tw[1])]
    except (TypeError, ValueError, IndexError, KeyError):
        return [4000, 7200]


def _artifact_paths(book_name=""):
    """产物速览的盘上事实（2026-11-04，作者第二次提这件事）。

    ## 治的病
    旧实现是前端拼的一串**固定相对路径**，只有 Word 那行查了 `latestDocx`：
    · 设定集/素材体检/整体大纲/素材清单 四行**从不看盘** —— 文件不存在照样给
      “预览 / 打开”两个按钮，点了报错（作者第 13 条“经典打不开素材体检报告，
      文件不存在”）；
    · Word 行的路径是 `output/{书名}_完整版.docx` **拼出来的**，而 `missing`
      问的是 `output/` 里最新那个 docx（可能是**上一本书**的残留）→ 结果就是
      “按钮可点、路径不存在”（作者第 20 条，第二次提）。
    判据必须只有一份：**盘上有什么就说什么**，路径也用盘上那个真实文件名。

    返回 `[{key,label,path,exists}]`；Word 只认**当前这本书**的成品
    （`output/` 里别的书的 docx 不算 —— 那是换书残留，点开就是另一本书）。
    """
    items = [
        ("setting", "设定集", "data/setting/setting.json"),
        ("material_review", "素材体检", "data/setting/material_review.md"),
        ("outline", "整体大纲", "data/outline/global.md"),
        ("manifest", "素材清单", "data/setting/materials_manifest.json"),
    ]
    out = []
    for key, label, rel in items:
        out.append({"key": key, "label": label, "path": rel,
                    "exists": (ROOT / rel).is_file()})
    # Word 成品：扫盘 → 只留当前书名的那些 → 取最新
    book = (book_name or "").strip()
    want = "output/" + (book + "_完整版.docx" if book else "")
    best = None
    out_dir = ROOT / "output"
    if out_dir.is_dir():
        for f in out_dir.glob("*.docx"):
            if not f.is_file():
                continue
            if book and not f.name.startswith(book):
                continue
            if best is None or f.stat().st_mtime > best.stat().st_mtime:
                best = f
    if best is not None:
        out.append({"key": "word", "label": "Word 成品",
                    "path": "output/" + best.name, "exists": True})
    else:
        out.append({"key": "word", "label": "Word 成品",
                    "path": want or "output/", "exists": False})
    return out


def _writing_session_block(progress, cfg):
    """会话账本（P2，2026-11-27）：只读展示 stage4 的会话水位与接力点。

    数据真源是 `progress.stages.4.session`（stage4 `_save_session` 写的），
    这里不复制换会话规则，也不在这里改会话。界面只需要回答三件事：
    这卷用的哪个会话、累计输入到水位的百分之几、上次写到第几章。
    """
    sess = (((progress.data.get("stages") or {}).get("4") or {}).get("session") or {})
    budget = int((cfg or {}).get("dsh", {}).get("session_token_budget") or 0)
    tokens = int(sess.get("tokens_in") or 0)
    relay_dir = ROOT / "data" / "state" / "relay"
    relays = sorted(relay_dir.glob("ch*.md")) if relay_dir.exists() else []
    return {
        "id": sess.get("id") or None,
        "last_chapter": int(sess.get("last_chapter") or 0),
        "tokens_in": tokens,
        "rotations": int(sess.get("rotations") or 0),
        "at": str(sess.get("at") or ""),
        "budget": budget,
        # 没有会话时不要报 0.0% —— 那会让人以为“已经开了一个 0 水位的会话”。
        "pct": (round(tokens / budget * 100, 1)
                if (sess.get("id") and budget > 0) else None),
        "relay_count": len(relays),
        "relay_latest": relays[-1].name if relays else "",
    }


def build_state():
    # 2026-09-29：这里原写死相对路径 "data/state/progress.json" —— 依赖进程 CWD。    # `--root` 场景（自动化验收 / 多书隔离）下 CWD 仍是发起进程的目录，
    # 于是 /state 会**静默读到另一个项目的 progress.json**：返回 200、内容却是别人的，
    # 不报错、很难发现（这正是“一律经 ROOT”那条纪律要防的事）。
    progress = ProgressManager(ROOT / "data" / "state" / "progress.json")
    # 阶段 8（Markdown 导出）此前被**整个排除**在 /state 之外：范围写死 range(1, 8)，
    # 前端 STAGE_NAMES 也只到 7。后果是用户“阶段 8 在客户端内直接不存在，只能靠
    # agent 提示的隐藏模式”——而 orchestrator 的 STAGES 本来就有 8。真源取
    # utils.stage_artifacts.STAGE_NAMES（已含 8），不再各写一份。
    from utils.stage_artifacts import STAGE_NAMES as _STAGE_NAMES
    _cfg, _proj = load_all()
    _total_ch = int((_proj or {}).get("book", {}).get("chapters") or 0) or None
    stages = [stage_status(progress, n, _total_ch) for n in sorted(_STAGE_NAMES)]
    # 运行态真相（F02，2026-11-03）：status=running 到底是"在跑"还是"上辈子留下的"。
    # 判据是记录里的 pid 还活不活（utils.liveness），不是"GUI 内存里有没有 job" ——
    # 命令行起的 run 也要能判对。
    from utils import liveness as _liveness
    _run = _liveness.run_status(progress)
    if _run.get("stale"):
        for _s in stages:
            if _s.get("status") == "running":
                _s["stale"] = True
                _s["stale_why"] = _run.get("why")
    gates = (_cfg or {}).get("gates", {})
    # 审批门集合（2026-11-05，试跑第 20 条）：**唯一判据**在 utils.approval_policy，
    # 这里只把结论透出去，前端不再自己拼“阶段几有门”。
    # 起因：界面按 “done 且未 approved” 判待审批，于是阶段 3（逐章大纲）跑完也长出一个
    # “确认”按钮，而 orchestrator 的审批门里根本没有 3 —— 用户按了放行，流水线却
    # 什么也没发生（AI 也说“阶段 3 没有审批门，原因不明”）。
    from utils.approval_policy import approval_stages as _approval_stages
    _approval = [int(s) for s in _approval_stages(gates)]
    cost_spent, calls, est = 0.0, 0, 0
    tokens_used, tokens_run = 0, None
    db_path = ROOT / "logs" / "runs.db"
    if db_path.exists():
        db = RunDB(db_path)
        try:
            row = db.conn.execute(
                "SELECT COALESCE(SUM(cost_yuan),0), COUNT(*), COALESCE(SUM(estimated),0)"
                " FROM cost_log").fetchone()
            cost_spent, calls, est = float(row[0]), int(row[1]), int(row[2])
            # token 级熔断的观测面（2026-10-03）：hermes 下金额恒 0，
            # 光看 ¥ 完全看不出"离闸门还有多远"。这里给**最近一次 run** 的累计
            # （run 语义 = 一次 orchestrator.run()；--from N 重跑 = 新 run）。
            tokens_run = db.conn.execute(
                "SELECT COALESCE(MAX(id),0) FROM runs").fetchone()[0] or None
            tokens_used = db.sum_tokens(tokens_run) if tokens_run else 0
        finally:
            db.close()
    # 裸目录（--root 指向还没有 config/ 的目录）时 load_all() 返回 (None, None)：
    # 上面每处都写了 `(_cfg or {})`，唯独这里漏了兜底 → 签完字 GET /state 抛
    # AttributeError 500。2026-11-19 用打包 runtime 实测到的（总账 #14）。
    from utils.engine import resolve_engine as _resolve_engine
    budget = (_cfg or {}).get("budget", {})
    # token 上限与预警线（判据在 cost_tracker：预设/归一/边界只有一份）
    from utils.cost_tracker import normalize_token_limit
    tl = normalize_token_limit(budget.get("token_limit"))
    latest = JOBS[JOBS_ORDER[-1]] if JOBS_ORDER else None
    try:
        archived = [p.name for p in (ROOT / "data" / "books").iterdir() if p.is_dir()]
    except (FileNotFoundError, OSError):
        archived = []
    return {
        "book": (load_all()[1] or {}).get("book", {}).get("name", ""),
        # 产物速览（2026-11-04）：**盘上事实**。前端不再自己拼路径 ——
        # 拼出来的路径会“按钮可点、文件不存在”（作者第 13/20 条）。
        "artifacts": _artifact_paths((_proj or {}).get("book", {}).get("name", "")),
        # 单章目标字数：前端算“本章写到哪”的分母（拿不到 chapter 里的值就回落
        # 出厂下限 5000）。2026-10-27：没有它，单章重写只能显示一个假百分比。
        "chapter_target_words": _chapter_target_words(_cfg),
        "project_dir": str(ROOT),
        # 执行形态 + 能跑管线的解释器（2026-10-17）：Electron 两种形态下都用
        # “能跑管线的那份 python”拉起 nf_api（安装态=自带 runtime，源码态=.venv），
        # 所以本进程解释器天然就是 CLI 该用的解释器 —— 简报/kickoff 直接引用，
        # 不再写裸 python（裸 python 缺 PyYAML 必被 interp_guard 拦，是拿错解释器）。
        "form": runtime_form(),
        "runtime_python": sys.executable,
        "allow_fake": ALLOW_FAKE,
        "has_work": sb_mod.has_work(),          # 新建项目向导用：工作区是否有数据
        "has_progress": (ROOT / "data" / "state" / "progress.json").exists(),  # 冷启动引导用：是否跑过流水线
        "archived": archived,                   # 已归档书列表（新建项目向导展示用）
        "stages": stages,
        # 运行态（F02）：{alive, stale, pid, since, stage, why}
        "runner": _run,
        "gates": gates,
        # 有效审批门（阶段号数组）：前端只认这个，别再按 “done 且未 approved” 猜。
        "approval_stages": _approval,
        "cost": {"spent_yuan": round(cost_spent, 4),
                 "calls": calls, "estimated_entries": est,
                 "limit_yuan": budget.get("limit_yuan", 300)},
        "latest_job": {k: latest[k] for k in ("id", "kind", "state", "result") if latest and k in latest},
        "current_job": CURRENT["id"],
        "budget": {
          "paused": progress.data.get("budget", {}).get("paused", False),
          # 熔断原因/建议（P0-5）：横幅和恢复对话框要能说清“为什么停、该调哪个键”。
          "paused_reason": progress.data.get("budget", {}).get("paused_reason", ""),
          "paused_message": progress.data.get("budget", {}).get("paused_message", ""),
          # token 级熔断的观测面（hermes 下金额恒 0，看不到 token 就只能靠猜）
          "tokens_used": int(tokens_used),
          "tokens_run_id": tokens_run,
          "token_limit": tl,
          "token_pct": (round(tokens_used / tl["max_total_tokens"] * 100, 2)
                        if tl.get("enabled") and tl.get("max_total_tokens") else None),
        },
        # GUI 要靠它显示“Agent 模式”开关的**真实**状态。
        # ⚠️ 前端读的是 `s.data.agent_mode`（顶层），而此前这个字段只存在于
        # `gates` 里 → `!!undefined` 恒 false → 开关永远显示“已关闭”，
        # 哪怕 system.yaml 里明明是 true（用户完全看不出真实权限状态）。
        "agent_mode": bool((gates or {}).get("agent_mode", False)),
        # 引擎（2026-11-25）：/models 下线后，前端与 HTTP 契约都从这里读引擎名。
        # 判据仍是 utils.engine.resolve_engine（唯一来源），不在这里复述规则。
        "engine": _resolve_engine(_cfg),
        # 会话账本（P2，2026-11-27）：只读；换会话仍由 stage4 的水位逻辑负责。
        "writing_session": _writing_session_block(progress, _cfg),
    }


def _fill_token_ctx(out, cfg, budget):
    """给 /costs/streaming 补 token 闸门读数与上下文来源（2026-11-05）。

    两处早退（没 runs.db / 没有 run）也要带着这两块返回 —— 空库时成本页仍要能
    说“这里没有账”，而不是整块卡片消失。
    """
    try:
        from utils.cost_tracker import normalize_token_limit as _norm
        tl = _norm(budget.get("token_limit"))
        out["token_limit"] = tl
        mx = int(tl.get("max_total_tokens") or 0)
        out["token_pct"] = (round(out.get("tokens_total", 0) / mx * 100, 2)
                            if tl.get("enabled") and mx else None)
    except Exception:                                          # noqa: BLE001
        out["token_limit"] = {}
        out["token_pct"] = None
    try:
        from utils import context_report as _cr
        out["context"] = _cr.snapshot(ROOT, cfg)
    except Exception as e:                                     # noqa: BLE001
        out["context"] = {"sources": [], "total_chars": 0,
                          "error": type(e).__name__ + ": " + str(e)[:160]}
    try:
        from utils.engine import resolve_engine
        out["engine"] = resolve_engine(cfg)
    except Exception:                                          # noqa: BLE001
        out["engine"] = "unknown"
    return out


def build_streaming_cost():
    """当前 run 的实时消耗 + 预算进度（GUI 成本页“当前运行”卡片）。

    “当前 run”= runs 表里 status='running' 的最新一条；没有则退化为最近一条 run
    （跑完后仍能看最后一次 run 的账）。数据全部取自 cost_log 实测记账；
    estimated_calls 是其中“按字符折算、尚未回填实测”的调用数，单独透出，
    让前端能标注“含估算”而不是把它混进实测数字里。
    """
    cfg, _proj = load_all()
    budget = cfg.get("budget", {}) or {}
    limit_yuan = float(os.environ.get("BUDGET_LIMIT_YUAN") or budget.get("limit_yuan", 300))
    cur_id = CURRENT["id"]
    cur_job = (JOBS.get(cur_id) or {}) if cur_id else {}
    out = {
        "ok": True,
        "running": bool(cur_id),
        "job_id": cur_id,
        "kind": cur_job.get("kind"),
        "job_started_at": cur_job.get("started_at"),
        "run_id": None, "run_status": None, "run_started_at": None,
        "spent_yuan": 0.0, "tokens_in": 0, "tokens_out": 0, "cache_read": 0,
        # token 可见性（2026-11-05，试跑第 23 条）：合计 / 单次最大输入（≈上下文规模）
        # / 占总闸门比例 —— 作者此前只能看到钱（hermes 下还恒 0）。
        "tokens_total": 0, "max_call_tokens_in": 0,
        "token_limit": {}, "token_pct": None,
        "calls": 0, "estimated_calls": 0,
        "limit_yuan": limit_yuan, "warn_ratio": budget.get("warn_ratio", 0.7),
        "pct": 0.0, "budget_left": limit_yuan,
        "elapsed_s": 0, "yield_yuan_per_min": 0.0,
    }

    db_path = ROOT / "logs" / "runs.db"
    if not db_path.exists():
        return _fill_token_ctx(out, cfg, budget)
    db = RunDB(db_path)
    try:
        # 取**最新一条 run**：有 job 在跑时最新 run 就是当前 run；
        # 不按 status='running' 过滤 —— 崩溃残留的旧 running 行会盖掉真实结果。
        row = db.conn.execute(
            "SELECT id, started_at, status FROM runs ORDER BY id DESC LIMIT 1").fetchone()
        if row is None:
            return _fill_token_ctx(out, cfg, budget)
        run_id, started_at, status = row[0], row[1], row[2]
        agg = db.conn.execute(
            "SELECT COALESCE(SUM(tokens_in),0), COALESCE(SUM(tokens_out),0),"
            " COALESCE(SUM(cache_read),0), COALESCE(SUM(cost_yuan),0), COUNT(*),"
            " COALESCE(SUM(estimated),0), COALESCE(MAX(tokens_in),0)"
            " FROM cost_log WHERE run_id=?",
            (run_id,)).fetchone()
        out.update({
            "run_id": run_id, "run_status": status, "run_started_at": started_at,
            "tokens_in": int(agg[0]), "tokens_out": int(agg[1]), "cache_read": int(agg[2]),
            "spent_yuan": round(float(agg[3]), 6),
            "calls": int(agg[4]), "estimated_calls": int(agg[5]),
            # 单次请求最大输入 = 这一轮里“上下文最重那一次”的规模（≈实际上下文占用）。
            # 不是平均值：平均值会把一章写作和一次关键词调用混在一起，看着很轻。
            "max_call_tokens_in": int(agg[6]),
        })
        out["tokens_total"] = out["tokens_in"] + out["tokens_out"]
        # 已耗时只在真有 job 在跑时给：否则“最后一次 run 至今”会算出几十小时的假时长
        t0 = None
        if out["running"]:
            for cand in (out["job_started_at"], started_at):
                if not cand:
                    continue
                try:
                    dt = datetime.strptime(cand, "%Y-%m-%dT%H:%M:%S")
                except ValueError:
                    continue
                t0 = dt if t0 is None else max(t0, dt)
        if t0 is not None:
            out["elapsed_s"] = max(0, int((datetime.now() - t0).total_seconds()))
    finally:
        db.close()

    out["budget_left"] = round(limit_yuan - out["spent_yuan"], 6)
    out["pct"] = round(out["spent_yuan"] / limit_yuan * 100, 2) if limit_yuan > 0 else 0.0
    if out["elapsed_s"] >= 30:
        out["yield_yuan_per_min"] = round(out["spent_yuan"] / (out["elapsed_s"] / 60.0), 6)
    return _fill_token_ctx(out, cfg, budget)


def _notify_stream_done(job_id, state, detail):
    """job **真正结束**时推唯一一条 SSE done（2026-10-27）。

    为什么不能由客户端包装器推：stage4 加强模式一章要调 k 次
    `run_task_stream`（逐群）。包装器若每次调用都推 done，SSE 在**第一群**
    就关闭 —— 后面的群、文件尾、最终结果全看不见（本轮 FakeClient 实测：
    93 个 token 后就 done，raw 根本没写）。

    一个 job 只结束一次，所以 done 只能由 `start_job` 的 worker 推。
    """
    with STREAMERS_LOCK:
        st = STREAMERS.get(job_id)
    if not st:
        return
    last = st.get("last_result") or {}
    stopped = bool(last.get("stopped"))
    payload = {
        "type": "done",
        "status": ("stopped" if (stopped and state == "ok") else state),
        "result": detail,
        "model": last.get("model", ""),
        "cost_yuan": last.get("cost_yuan", 0),
        "exit_code": last.get("exit_code", 0 if state == "ok" else -1),
    }
    try:
        st["queue"].put_nowait(payload)
    except queue.Full:
        pass


def start_job(kind, fn):
    """创建并启动一个后台 job。返回 (job_id, error)。"""
    with LOCK:
        if CURRENT["id"]:
            cur = JOBS.get(CURRENT["id"], {})
            if cur.get("state") == "running":
                return None, "已有任务在跑: " + CURRENT["id"] + "（" + cur.get("kind", "") + "）"
        job_id = time.strftime("%Y%m%d_%H%M%S_") + uuid.uuid4().hex[:6]
        job = {"id": job_id, "kind": kind, "state": "running",
               "started_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "result": None}
        JOBS[job_id] = job
        JOBS_ORDER.append(job_id)
        while len(JOBS_ORDER) > JOB_TTL:
            JOBS.pop(JOBS_ORDER.pop(0), None)
        CURRENT["id"] = job_id

    def _worker():
        state, detail = "failed", ""
        # 日志边界（P3，2026-11-03）：日志是共享追加流，不画边界就分不清
        # "这次 job 的输出"和"上一次 run 的历史"。/logs/tail?job= 靠这两行切片。
        try:
            from utils.run_log import append_line, job_marker
            append_line(job_marker(job_id, "start"), level="info")
        except Exception:                                    # noqa: BLE001
            pass
        try:
            ok, detail = fn()
            state = "ok" if ok else "failed"
        except SystemExit as e:
            detail = str(e)
        except Exception as e:                               # noqa: BLE001
            detail = type(e).__name__ + ": " + str(e)[:300]
        finally:
            with LOCK:
                JOBS[job_id]["state"] = state
                JOBS[job_id]["finished_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
                JOBS[job_id]["result"] = detail
                if CURRENT["id"] == job_id:
                    CURRENT["id"] = None
            try:
                from utils.run_log import append_line, job_marker
                append_line(job_marker(job_id, "end", state), level="info")
            except Exception:                                # noqa: BLE001
                pass
            _notify_stream_done(job_id, state, detail)
            clear_stop(job_id)

    threading.Thread(target=_worker, daemon=True).start()
    return job_id, None


# ---- 动作实现（与 CLI 同源） ----

def _rc_to_result(rc):
    """把 orchestrator 退出码翻译成 job 结果元组 (ok, detail)。

    退出码语义（orchestrator 模块 docstring）：
      0=完成 1=阶段失败 2=预算熔断 3=等待审批/审阅 4=用户中断
    3 与 4 都不是“失败”：3 是审批门正常暂停，4 是用户主动停止 → 不标红。
    """
    if rc == 4:
        return True, "用户中断（exit=4）"
    if rc == 3:
        # 3 有三条来路：审批门暂停、**按范围完成（部分完成）**（2026-11-03）、
        # **engine=self 等外部执行**（2026-11-04）。后两条都不是"审批"，
        # 说成审批会让作者去找一个不存在的确认按钮。
        try:
            _pg = ProgressManager(ROOT / "data" / "state" / "progress.json")
            _stages = (getattr(_pg, "data", {}) or {}).get("stages", {}) or {}
            _st4 = _stages.get("4") or {}
        except Exception:                                    # noqa: BLE001
            _stages, _st4 = {}, {}
        if _st4.get("status") == "partial":
            return True, ("按范围完成（部分）：还有第 %s 章没写 —— 补上范围再跑即可续写"
                          % (_st4.get("chapters_left") or []))
        # stage4 之后的审稿门（2026-11-24）：`review_after_stage4` 默认开，
        # 阶段 4 一跑完就 return 3 停下等你看审稿报告。原来这里只回一句
        # “exit=3（等待审批）”—— 那句在界面上等于什么都没说，用户不知道
        # 该点哪儿。这里单列出来，指到具体页签。
        if _st4.get("status") == "done" and _st4.get("review_report"):
            return True, ("阶段 4 写完了，审稿报告已生成 —— 去“审稿”页看报告，"
                          "然后点“确认放行并继续”进阶段 5")
        # engine=self：任务书已出，等外部把产物写到盘上（零 token，重跑即续）
        _ext = [(k, v) for k, v in _stages.items()
                if isinstance(v, dict) and v.get("status") == "awaiting_external"]
        if _ext:
            _k, _v = _ext[0]
            _n = len(_v.get("tasks") or [])
            return True, ("任务书已生成（阶段 %s，%d 份）—— 执行完把产物写到位再重跑即可"
                          "（engine=self，重跑零 token）" % (_k, _n))
        return True, "exit=3（等待审批，属正常门暂停）"
    return (rc == 0), "exit=" + str(rc)


def clear_budget_pause():
    """清 progress.json 的 budget.paused 旗标。返回 True = 这次真的清掉了。

    为什么要清（2026-11-26，卡“恢复运行点了两次没反应”）：paused 是**展示旗标**
    （界面横幅 + “为什么停了”），真正的闸门是 CostTracker.status() —— 它按**当前**
    阈值重算。用户点“恢复运行”＝他已经调过阈值或决定继续；不清旗标，横幅会一直挂着，
    界面上就看不出“恢复成功”，用户只能靠外部查盘才敢确认。
    """
    try:
        prog = ProgressManager(ROOT / "data" / "state" / "progress.json")
        b = prog.data.get("budget") or {}
        if not b.get("paused"):
            return False
        b["paused"] = False
        b["paused_reason"] = ""
        b["paused_message"] = ""
        prog.data["budget"] = b
        prog.save()
        return True
    except Exception as e:                                    # noqa: BLE001
        print("[nf_api] ⚠ 清 budget.paused 失败（不影响启动）: %s" % e)
        return False


def act_run_stage(cfg, only_stage, from_stage, chapters=None, stage1_cleanup=False):
    """创建阶段运行动作（非流式路径）。

    ``chapters`` 只对阶段 4 有意义（2026-11-02，清单第 1 条“没法定跑到哪为止”）。
    ``stage1_cleanup`` 只对阶段 1 有意义：素材页“重新归并清理”强制全量并
    不把 canon 放进提示词；只有调用方明确要清理时才把参数传给 orchestrator。
    """
    client = _client_or_none_for_self(cfg, "default")

    def _fn():
        kw = dict(from_stage=from_stage, only_stage=only_stage,
                  client=client, chapters=chapters)
        if stage1_cleanup:
            kw["cleanup_stage1"] = True
        return _rc_to_result(orch_run(**kw))
    return _fn


def _prepare_chapter_rewrite(n):
    """重写前的准备：把旧稿移走 + 备份 + 清完成标记。返回备份相对路径（无旧稿则 None）。

    单独抽出来是**为了可单测**：这部分的三条正确性比"能不能跑 orchestrator"更值得
    钉住 —— 移走而不是删除（stage4 不备份，这是唯一后悔药）、备份必须落在
    rewrite_backup/、完成标记必须清掉（否则中途状态自相矛盾）。
    """
    raw = ROOT / "data" / "chapters" / "raw" / ("%02d.md" % n)
    bak_rel = None
    had_raw = raw.exists()
    if had_raw:
        bak_dir = ROOT / "data" / "chapters" / "rewrite_backup"
        bak_dir.mkdir(parents=True, exist_ok=True)
        ts = time.strftime("%Y%m%d_%H%M%S")
        dst = bak_dir / ("%02d_%s.md" % (n, ts))
        shutil.move(str(raw), str(dst))
        bak_rel = dst.relative_to(ROOT).as_posix()
        print(f"[rewrite] 第{n}章旧稿已移到 {bak_rel}（不满意可从那里捞回）")
    # 段群缓存（加强模式）：只有在**旧稿存在**时才作废 —— 那代表"对一章已完成
    # 的稿子发起新一轮重写"，复用旧群等于没重写（用户点了重写却拿到原文，静默）。
    # 旧稿**不存在** = 上一次重写中途崩了/被杀了，这时保留已完成群正是断点续跑的
    # 价值（本轮实测：5 群都在盘上，重启后零 token 拼装即可）。两种语义靠这一条
    # 判据分开，不额外引入状态标记。
    if had_raw:
        try:
            # 直接用 ROOT 拼路径，不复用 enhanced_chapter.clear_parts —— 那是相对
            # 路径常量（依赖 CWD），`--root` 与 CWD 不同时会删到另一个项目。
            parts = ROOT / "data" / "chapters" / "_parts" / ("%02d" % n)
            if parts.exists():
                shutil.rmtree(parts, ignore_errors=True)
            print(f"[rewrite] 第{n}章旧段群缓存已作废（新一轮重写，不复用旧群）")
        except Exception as e:                               # noqa: BLE001
            print(f"[rewrite] 清理段群缓存失败（不影响重写）: {type(e).__name__}: {e}")
    try:
        prog = ProgressManager(ROOT / "data" / "state" / "progress.json")
        st = prog.data.setdefault("stages", {}).setdefault("4", {})
        cc = list(st.get("completed_chapters") or [])
        if n in cc:
            st["completed_chapters"] = [x for x in cc if x != n]
            prog.save()
            print(f"[rewrite] 第{n}章完成标记已清除（重写后会重新记上）")
    except Exception as e:                                   # noqa: BLE001
        print(f"[rewrite] 清完成标记失败（不影响重写）: {type(e).__name__}: {e}")
    return bak_rel


def _book_total_chapters():
    """总章数（恢复旧稿后判断 stage4 该不该回到 done）。读不到就返回 0。"""
    try:
        _, proj = load_all()
        return int((proj.get("book") or {}).get("chapters") or 0)
    except Exception as e:                                   # noqa: BLE001
        print(f"[rewrite] 读总章数失败（不影响旧稿恢复）: {type(e).__name__}: {e}")
        return 0


def _latest_chapter_backup(n):
    """该章最新一份重写备份。文件名带时间戳（NN_YYYYmmdd_HHMMSS.md），
    按名字排序即按时间排序 —— 不依赖文件系统 mtime（复制/解压会打乱它）。"""
    bak_dir = ROOT / "data" / "chapters" / "rewrite_backup"
    if not bak_dir.is_dir():
        return None
    hits = sorted(p for p in bak_dir.glob("%02d_*.md" % n) if p.is_file())
    return hits[-1] if hits else None


def _restore_chapter_after_failed_rewrite(n):
    """重写失败后把旧稿放回 raw/（数据安全网）。返回备份相对路径；没动手则 None。

    ## 为什么必须自动做（2026-10-27 实测事故）

    `_prepare_chapter_rewrite` 是**移动**旧稿而不是复制（原位置必须不存在，否则
    stage4 判该章已完成、根本不重写）。可重写一旦失败，**没有任何人负责把它放回**：
    实测《潮汐档案》第 3 章模型连续三次“未生成章节文件”→ raw/03.md 缺失、
    stage4 变 failed、completed_chapters 少一章，界面看起来“章节凭空消失”，
    旧稿只剩在 rewrite_backup/ 里。这是数据安全网，不是新功能。

    ## 判据（三条都不可松）

    - **只在 raw/NN.md 不存在时动手**：已有新稿（哪怕半成品）一律不覆盖 ——
      覆盖会把“用户中途停止后想续写”变成“旧稿盖掉新稿”。
    - **复制而不是移动**：备份留在原处，这次恢复本身也可反悔。
    - **不虚报完成**：只补这一章的完成标记；阶段状态按“全书章是否都齐”定，
      不齐就回 pending，并把失败那轮的 started_at/finished_at 清掉
      （否则界面显示“阶段刚跑过并失败”，而事实是“已回到重写前”）。
    """
    raw = ROOT / "data" / "chapters" / "raw" / ("%02d.md" % n)
    if raw.exists():
        return None
    src = _latest_chapter_backup(n)
    if src is None:
        print(f"[rewrite] 第{n}章重写失败，且 rewrite_backup/ 里没有该章备份可恢复")
        return None
    try:
        raw.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(str(src), str(raw))
    except OSError as e:
        print(f"[rewrite] 第{n}章旧稿恢复失败: {type(e).__name__}: {e}")
        return None
    rel = src.relative_to(ROOT).as_posix()
    print(f"[rewrite] 第{n}章重写未生成新稿 —— 已把旧稿从 {rel} 复制回 raw（备份保留）")
    try:
        prog = ProgressManager(ROOT / "data" / "state" / "progress.json")
        prog.mark_chapter_done(n)          # 顺带清掉该章的 failed_chapters 留痕
        st = prog.data.setdefault("stages", {}).setdefault("4", {})
        for _k in ("started_at", "finished_at", "failed_count"):
            st.pop(_k, None)
        total = _book_total_chapters()
        done = set(prog.completed_chapters(4))
        if total and all(i in done for i in range(1, total + 1)):
            prog.set_stage(4, "done")
        else:
            prog.set_stage(4, "pending")
    except Exception as e:                                   # noqa: BLE001
        print(f"[rewrite] 第{n}章旧稿已放回，但进度状态回写失败（不影响正文）: "
              f"{type(e).__name__}: {e}")
    return rel


def _rewrite_job_result(n, ok, detail, had_old_draft):
    """重写 job 的统一收尾：失败且新稿没落盘 → 恢复旧稿并改写结果文案。

    文案要能让用户知道**两条事实**：① 这次重写失败了（不是成功）；
    ② 旧稿还在（没有丢数据）。含糊其辞会让人以为章节被弄坏了。
    """
    if ok:
        return ok, detail
    restored = _restore_chapter_after_failed_rewrite(n)
    if restored:
        return False, ("重写第 %d 章失败，**旧稿已自动恢复**（%s）—— raw/ 回到重写前"
                       "状态，可排查模型/网络后重试" % (n, restored))
    if had_old_draft:
        return False, (detail + "；旧稿未恢复到 raw/ —— 请从 "
                       "data/chapters/rewrite_backup/ 手工捞回")
    return ok, detail


def act_rewrite_chapter(cfg, n):
    """重写单章（2026-10-26，GUI“重写本章”）。

    ## 为什么必须"移走文件"，不能只清进度标记

    `stage4` 决定"这一章要不要写"看的是**盘上文件的合格性**，不是 progress：

        todo = [n for n in range(1, total+1) if n not in verified ...]

    而 `verified` 由 `is_chapter_complete(raw/NN.md)` 逐章重判。所以：
    - 只清 `completed_chapters` → 文件还在且合格 → 仍判已完成，不写
    - 文件合格但标记缺失 → 被当"孤儿章"**只补账、不重调 LLM**（更隐蔽）

    两种都不重写。唯一可靠的做法是让第 N 章在盘上**不存在**（见
    `_prepare_chapter_rewrite`）。

    ## 为什么用环境变量

    `orch_run` 的签名被四条路径共用，为一个 GUI 动作改公共签名不划算；
    `start_job` 保证同一时刻只有一个 job（互斥），不会互抢。

    ## 失败必须把旧稿放回（2026-10-27 数据安全网）

    “移走”是没有后悔药的动作：模型连续几次“未生成章节文件”后 stage4 判失败，
    旧稿就只剩在 rewrite_backup/ 里，界面看着像章节被删了。所以 job 收尾统一走
    `_rewrite_job_result` —— 失败且新稿未落盘时自动复制备份回 raw/ 并补回完成
    标记；异常穿透路径同样先恢复再抛。
    """
    def _fn():
        bak = _prepare_chapter_rewrite(n)
        os.environ["NF_STAGE4_ONLY"] = str(n)
        # 单章重写只写稿：不跑 review_after_stage4 等后置钩子（否则一次重写
        # 还要顺带审全章，十几分钟变半小时+，用户没要求）。
        os.environ["NF_SKIP_POST_STAGE"] = "1"
        try:
            # 复用现有的阶段运行动作工厂（不另写一份 orch_run 调用）：
            # 退出码翻译、客户端构造、流式/非流式差异都只有那一份实现。
            # 顺带满足“S2 回归护栏”：那条护栏禁止在工厂之外裸传阶段号参数。
            ok, detail = act_run_stage(cfg, 4, 4)()
        except BaseException:
            # 异常穿透也要把旧稿放回：旧稿已被 _prepare 移走，一次崩溃
            # 不该留下一本缺章的书（2026-10-27 数据安全网）。
            _restore_chapter_after_failed_rewrite(n)
            raise
        finally:
            os.environ.pop("NF_STAGE4_ONLY", None)
            os.environ.pop("NF_SKIP_POST_STAGE", None)
        return _rewrite_job_result(n, ok, detail, bool(bak))
    return _fn


def act_rerun_chapter(cfg, n, through=6, refresh_judge=False):
    """单章纵向重跑（2026-11-04，task-20261104-002）：第 N 章的 4→5→6。

    ## 与 `/chapters/rewrite` 的区别

    - `/chapters/rewrite`：**只重写正文**（阶段 4）。检查稿/润色稿/评审/判定仍是旧的，
      界面文案也如实这么说 —— 适合"只想换一版正文，下游我自己再定"。
    - 本动作：把**这一章的**下游一起作废并重算（`utils/chapter_rerun.prepare`），
      其他章一个字节不动。适合"这一章成品我不满意，别的章别动"。

    ## 为什么一次 run 跑 4/5/6 三个阶段

    三次 `orch_run` 会在 `runs.db` 留三条彼此无关的记录，事后分不清是哪次重跑；
    而 `stages=[4,5,6]` + `chapters={n}` 只开一条 run，`NF_SKIP_POST_STAGE=1`
    也不触发整本审稿/自动重写。上游没放行（stage5 改稿待裁定）时由
    orchestrator 的"上游未放行不许进下游"闸停下，退出码 3。
    """
    _through = 6 if int(through) >= 6 else (5 if int(through) >= 5 else 4)
    stages = [s for s in (4, 5, 6) if s <= _through]
    client = _client_for_env(cfg, "default")

    def _fn():
        from utils import chapter_rerun
        prep = chapter_rerun.prepare(ROOT, n, _through)
        had_old = any("rewrite_backup" in p for p in prep.get("moved") or [])
        os.environ["NF_STAGE4_ONLY"] = str(n)
        # 单章重跑不跑"跑完整阶段才该做"的后置钩子（审稿/自动重写/阶段快照）；
        # 本轮自己的快照由 chapter_rerun.prepare 负责（import_guard）。
        os.environ["NF_SKIP_POST_STAGE"] = "1"
        # runs.db 里记成 rerun，而不是一条看不出调用方的 stages=[4, 5, 6]
        os.environ["NF_RUN_PLAN"] = "rerun_ch%02d through=%d" % (n, _through)
        try:
            rc = orch_run(from_stage=4, stages=stages,
                          client=client, chapters={int(n)})
        except BaseException:
            _restore_chapter_after_failed_rewrite(n)
            raise
        finally:
            os.environ.pop("NF_STAGE4_ONLY", None)
            os.environ.pop("NF_SKIP_POST_STAGE", None)
            os.environ.pop("NF_RUN_PLAN", None)

        ok, detail = _rewrite_job_result(n, *_rc_to_result(rc), had_old)
        notes = []
        try:
            notes = chapter_rerun.settle(ROOT, n, _through, refresh_judge=refresh_judge)
        except Exception as e:                               # noqa: BLE001
            notes = ["收尾重算失败（正文不受影响）：%s: %s" % (type(e).__name__, str(e)[:120])]

        # 报**盘上事实**：这一步到底把哪几层重做了什么（别让用户猜）
        try:
            pg = ProgressManager(ROOT / "data" / "state" / "progress.json")
            st5 = (pg.data.get("stages", {}) or {}).get("5", {}) or {}
            st6 = (pg.data.get("stages", {}) or {}).get("6", {}) or {}
            if st5.get("status") == "awaiting_review":
                notes.append("第 %d 章改稿等待你逐条裁定（“审稿”页）—— 勾完再重跑本动作即续上" % n)
            elif _through >= 6 and st6.get("status") != "done":
                notes.append("第 %d 章润色未完成（阶段 6 状态：%s）"
                             % (n, st6.get("status") or "未知"))
        except Exception:                                    # noqa: BLE001
            pass
        if prep.get("backup_dir"):
            notes.append("旧产物备份：%s" % prep["backup_dir"])
        if notes:
            detail = detail + "；" + "；".join(notes)
        return ok, detail
    return _fn


def _rewrite_file_tail(n, q, stop_ev):
    """把正在写的第 n 章文件尾部推进 SSE 队列（2026-10-27）。

    为什么需要：hermes / 外部 agent 用 `write_file` 写正文，stream-json 的 text
    事件里没有正文。用户“连写到哪里都看不到”——文件尾部才是可核对的事实。
    同时推 `words/bytes`，前端不必自己数。
    """
    from utils.verify_chapter import count_cn_words
    parts = ROOT / "data" / "chapters" / "_parts" / ("%02d" % n)
    raw = ROOT / "data" / "chapters" / "raw" / ("%02d.md" % n)
    last = {}
    while not stop_ev.is_set():
        targets = sorted(parts.glob("g*.md")) if parts.is_dir() else []
        if raw.exists():
            targets.append(raw)
        for p in targets:
            try:
                size = p.stat().st_size
            except OSError:
                continue
            key = str(p)
            if last.get(key) == size:
                continue
            last[key] = size
            try:
                text = nf_read_text(p)
            except OSError:
                continue
            try:
                q.put_nowait({
                    "type": "file",
                    "chapter": n,
                    "name": p.name,
                    "text": text[-1200:],
                    "bytes": size,
                    "words": count_cn_words(text),
                })
            except queue.Full:
                pass
        stop_ev.wait(2.0)


def act_rewrite_chapter_streamed(cfg, n, preview_job_id, stream_q, stop_ev):
    """重写单章的流式路径：与 act_rewrite_chapter 同一套准备，差别只在外层。

    - 复用 `act_run_stage_streamed`（客户端包装 / 退出码翻译 / STREAMERS 注册
      都只有那一份实现）；
    - 额外起一个“文件尾”看门狗：正文写进 `_parts/NN/gK.md` / `raw/NN.md` 时
      推 SSE `{type:"file"}`，让界面看得见“写到哪里”。
    """
    def _fn():
        bak = _prepare_chapter_rewrite(n)
        os.environ["NF_STAGE4_ONLY"] = str(n)
        os.environ["NF_SKIP_POST_STAGE"] = "1"
        tail_stop = threading.Event()
        threading.Thread(target=_rewrite_file_tail,
                         args=(n, stream_q, tail_stop), daemon=True).start()
        try:
            ok, detail = act_run_stage_streamed(cfg, 4, 4, preview_job_id,
                                                stream_q, stop_ev)()
        except BaseException:
            _restore_chapter_after_failed_rewrite(n)
            raise
        finally:
            tail_stop.set()
            os.environ.pop("NF_STAGE4_ONLY", None)
            os.environ.pop("NF_SKIP_POST_STAGE", None)
        return _rewrite_job_result(n, ok, detail, bool(bak))
    return _fn


def act_run_stage_streamed(cfg, only_stage, from_stage, preview_job_id,
                           stream_q, stop_ev, chapters=None):
    """创建阶段运行动作（流式路径）。

    与 act_run_stage 共用 _rc_to_result，**唯一差异**是套一层流式客户端包装。
    两条路径的退出码翻译逻辑不再各写一份 —— 这是 2026-09-19 修复 only_stage
    未定义缺陷（S2）时消除的结构性温床：平行分支必然“改一处漏一处”。
    """
    def _fn():
        client = _client_or_none_for_self(cfg, "default")
        # 用真实的 job_id 替换占位
        real_job = CURRENT.get("id", preview_job_id)
        with STREAMERS_LOCK:
            STREAMERS.pop(preview_job_id, None)
            STREAMERS[real_job] = {
                "queue": stream_q,
                "stop": stop_ev,
                "text": [],
            }
        client = _wrap_client_for_streaming(client, real_job)
        return _rc_to_result(orch_run(from_stage=from_stage, only_stage=only_stage,
                                      client=client, chapters=chapters))
    return _fn


def act_run_stages(cfg, stages):
    """自由模式（活一）：一次跑勾选的多道工序。

    与 `act_run_stage` 的差别只有“执行哪些阶段”这一个入参 —— `orch_run(stages=…)`
    内部走同一套已完成跳过 / 审批门 / 熔断 / 规划四态，这里不再复述一遍。
    """
    client = _client_or_none_for_self(cfg, "default")
    chosen = list(stages)

    def _fn():
        return _rc_to_result(orch_run(stages=chosen, client=client))
    return _fn


# 阶段产物表与判定（完成判定挂产物，2026-10-11 甲2）—— 单源在 utils/stage_artifacts：
# 完成判定的咽喉在 orchestrator，而本文件已顶层 `from orchestrator import run`（单向），
# 反向 import 会成环 → 表与判定下沉 utils，两边同引一份。
from utils.stage_artifacts import missing_artifacts as _missing_artifacts


def missing_artifacts(stage):
    """返回该阶段缺失/为空的产物路径列表（保留原签名；root = 本服务 ROOT）。

    “空文件”判据为 2026-10-11 新增：0 行产物此前被 exists() 放行走完审批门。
    """
    return _missing_artifacts(stage, ROOT)


def act_skip_stage(stage, reason=""):
    """人工跳过阶段：只改 progress.json 状态（done + 已审批），不动任何产物文件。

    存在的意义：某阶段因素材/上游问题反复失败时，用户需要能手工放行后续阶段继续跑，
    而不是只能反复重试或整条管线卡死。跳过后仍可用 /reject 打回回到原状态。
    """
    progress = ProgressManager(ROOT / "data" / "state" / "progress.json")
    progress.set_stage(stage, "done",
                       skipped=True,
                       skipped_at=datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
                       skip_reason=reason or "")
    progress.set_approved(stage, True)
    missing = missing_artifacts(stage)
    msg = "阶段" + str(stage) + " 已标记完成（人工跳过，未生成产物）"
    if missing:
        msg += "；该阶段产物缺失：" + "、".join(missing) + " —— 下游阶段可能因此失败"
    return True, msg


def act_project_create(name, genre=None, chapters=None, style_notes=None,
                       author=None, archive_current=True, force=False,
                       preset_applied=False, import_vault=False):
    """新建项目：归档当前工作区 → 初始化空工作区 → 写入 project.yaml 基本信息。

    这是“一键新建项目”的完整语义（此前必须手工改 project.yaml + 手动归档）。
    护栏：
      · 书名必填、章节数 1-999，非法值直接退回，不落地任何改动
      · 当前工作区有内容且 archive_current=False 时**拒绝执行**（绝不静默清空书稿）
      · 动手前先 snapshot，归档沿用 switch_book.archive（先移后删，失败可回滚）
    返回 (ok, message)。

    `preset_applied=True`（新建项目向导在第 0 步已铺设出厂预设）时**跳过
    快照/归档/初始化**，只定向改写 project.yaml：工作区本身就是新项目（预设素材
    刚铺进去），再走一遍归档会把 `materials/`（归档根项）连同刚铺的素材一起搬进
    书档 → 新书阶段 1 必报“materials/raw 无素材且无既有设定集”（2026-10-24
    用户实测：铺设→创建→试跑 9 秒即败）。旧项目的归档已在铺设时完成（replace）。
    """
    name = (name or "").strip()
    if not name:
        return False, "书名不能为空"
    if any(ch in name for ch in ("/", "\\", ":", "*", "?", '"', "<", ">", "|")):
        return False, "书名不能包含 \\ / : * ? \" < > | 这些字符"
    try:
        n_ch = int(chapters) if chapters not in (None, "") else None
    except (TypeError, ValueError):
        return False, "章节数必须是整数"
    if n_ch is not None and not (1 <= n_ch <= 999):
        return False, "章节数须在 1-999 之间"

    notes = []
    if preset_applied:
        # 预设工作区原样保留：不快照（没有破坏动作）、不归档（素材就是新书的输入）、
        # 不 init_empty（骨架已在铺设时建好，且它会清出厂标记）。
        notes.append("沿用已铺设的预设工作区（素材保留）")
    else:
        cur = None
        try:
            cur = sb_mod.current_book_name()
        except Exception:
            cur = None
        has_work = False
        try:
            has_work = sb_mod.has_work()
        except Exception:
            has_work = False

        if has_work:
            if not archive_current and not force:
                return False, ("当前工作区还有“%s”的数据。新建项目会清空工作区，"
                               "请先勾选“归档当前项目”，或用“项目”页签手动归档。"
                               % (cur or "未命名"))
            # 破坏性操作前先快照（与 /project/init 同口径），失败只记一笔不阻断
            try:
                snap_mod.snapshot("project_create")
                notes.append("已快照 current")
            except Exception as e:
                notes.append("快照失败（不阻断）: " + str(e)[:60])
            target = cur or name
            ok, msg = sb_mod.archive(target, yes=True, force=True)
            if not ok:
                return False, "归档当前项目失败，已中止（未做任何改动）: " + str(msg)
            notes.append("已归档“%s”" % target)

        ok, msg = sb_mod.init_empty()
        if not ok:
            return False, "初始化空工作区失败: " + str(msg)
        notes.append(msg)

    ok2, msg2 = pc_set_book({
        "name": name,
        "genre": genre if (genre or "").strip() else None,
        "chapters": n_ch,
        "style_notes": style_notes if (style_notes or "").strip() else None,
        "author": author if (author or "").strip() else None,
    })
    if not ok2:
        return False, ("工作区已就绪，但写入 config/project.yaml 失败: " + str(msg2)
                       + "（可手工填写后重试）")
    notes.append(msg2)
    # 从设定库带入设定（2026-12-06）：作者口径“换书/新建书时给一个勾选，默认开”。
    # **建项目本身不因此失败**：合并不了（没绑库 / 库目录不在 / JSON 坏）只记一笔，
    # 书照建 —— 新建项目是主操作，导入设定是附加项，反过来的失败语义会让用户
    # 建不出书却不知道为什么。
    if import_vault:
        try:
            import obsidian_integrate as _oi
            st = _oi.merge_vault_into_setting(root=ROOT)
            if st.get("empty_source"):
                notes.append("设定库没有可带入的条目（可能五类目录还没指）")
            else:
                notes.append("从设定库带入：新增 %d 条、补空 %d 处、分歧 %d 处"
                             % (st["added_count"], st["filled_count"], st["conflict_count"]))
        except ValueError as e:
            notes.append("未带入设定库内容（%s）" % str(e)[:80])
        except Exception as e:                               # noqa: BLE001
            notes.append("设定库合并不成功（不影响建项目）：%s"
                         % (type(e).__name__ + ": " + str(e)[:60]))
    return True, "；".join(notes)


def act_approve(stage, revoke):
    # 丙4 分段审批闸：与 approve.py CLI 调**同一份**判据（单源，防漂移）。
    # 放在任何写操作之前 —— 先判后写，拦下时 progress.json 一个字节都没动。
    if not revoke and stage == 2:
        from utils.outline_segments import gate_status
        cfg, _ = load_all()
        ok, why = gate_status(str(ROOT), cfg=cfg, stage=stage)
        if not ok:
            # 单行：这条会进 GUI 的单行 toast，多行会折成一坨
            return False, ("阶段2 分段审批未全过，暂不放行：" + why)
    progress = ProgressManager(ROOT / "data" / "state" / "progress.json")
    progress.set_approved(stage, not revoke)
    status = progress.stage_status(stage)
    action = "已撤销" if revoke else "已确认"
    warn = None
    if not revoke and status != "done":
        warn = "阶段" + str(stage) + " 尚未完成（" + status + "），审批在完成后才生效"
    return (warn is None), (warn or ("阶段" + str(stage) + " " + action + "（" + status + "）"))


def act_reject(stage, reason, dry_run):
    progress = ProgressManager(ROOT / "data" / "state" / "progress.json")
    ok, msgs = reject_mod.reject_stage(progress, stage, reason or "", dry_run=dry_run)
    return ok, "\n".join(msgs)


def act_refine_outline(feedback, dry_run):
    import refine_outline
    from utils.db import RunDB
    from utils.cost_tracker import CostTracker
    cfg, proj = load_all()
    # 成本记账（与 `act_auto_rewrite_run` 同范式）：不记账的话从控制台迭代
    # 也查不到花了多少钱 —— 那正是“迭代成本”这一维度缺失的原因。
    # 记账初始化失败不阻断精修（记一条日志即可，不能因为记账把活停了）。
    db, cost, run_id = None, None, None
    if not dry_run:
        try:
            budget = cfg.get("budget", {}) or {}
            db = RunDB(ROOT / "logs" / "runs.db")
            cost = CostTracker(db, limit_yuan=budget.get("limit_yuan", 300),
                               warn_ratio=budget.get("warn_ratio", 0.7),
                               # token 级熔断与 orchestrator 同源（hermes 下 ¥ 恒 0）
                               token_limit=budget.get("token_limit"))
            run_id = db.start_run(plan_json="outline_refine_api")
        except Exception as e:                              # noqa: BLE001
            print(f"[api] ⚠ 大纲精修记账初始化失败（本轮费用不进账本）: {e}")
            db, cost, run_id = None, None, None
    ok = False
    try:
        ok, msg = refine_outline.run_refine(cfg, proj, feedback or "",
                                            client=_client_for_env(cfg, "default"),
                                            dry_run=dry_run,
                                            db=db, cost=cost, run_id=run_id)
    finally:
        if db is not None and run_id is not None:
            try:
                db.finish_run(run_id, "done" if ok else "failed")
            except Exception as e:                          # noqa: BLE001
                print(f"[api] ⚠ 大纲精修运行记录收尾失败: {e}")
    return ok, msg


def act_refine_chapter(chapter, feedback, dry_run):
    import refine_chapter
    cfg, proj = load_all()
    ok, msg = refine_chapter.run_refine(cfg, proj, chapter, feedback or "",
                                        client=_client_for_env(cfg, "default"),
                                        dry_run=dry_run, root=ROOT)
    return ok, msg


def act_refine_paragraph(chapter, paragraph_index, feedback, dry_run):
    import refine_paragraph
    cfg, proj = load_all()
    ok, msg, backup, version = refine_paragraph.run_paragraph_refine(
        cfg, proj, chapter, paragraph_index, feedback or "",
        client=_client_for_env(cfg, "polisher"),
        dry_run=dry_run, root=ROOT)
    return ok, msg


def act_field_candidates(chapter, field, note):
    """定向改写候选生成（第 3 件 · C 兜底）。

    单轮直调产出 2-3 个候选改写，**不碰章大纲** —— 用户挑中哪个、要不要改，
    由他在 GUI 里决定，选定后走 /outline/field/submit 落成提案（进待审队列，
    批准才写回）。Hermes 不在场时讨论入口不断，靠的就是这条轻链路。

    返回 (ok, detail)：detail 是候选 dict（供前端挑）或错误文案。
    """
    from utils import field_refine
    cfg, _ = load_all()
    db = RunDB(ROOT / "logs" / "runs.db")
    try:
        ok, err, payload = field_refine.generate_candidates(
            chapter, field, note=note, client=_client_for_env(cfg, "outliner"),
            cfg=cfg, db=db)
        return ok, (payload if ok else err)
    finally:
        db.close()


def act_field_submit(chapter, field, text, why, note, basis=None):
    """把选定的候选落成提案（不直接写章大纲 —— 写回归用户批准）。"""
    from utils import field_refine
    ok, err, rel = field_refine.submit_chosen(chapter, field, text, why=why,
                                              note=note, basis=basis)
    if not ok:
        return False, err
    return True, {"proposal": rel,
                  "message": "提案已落盘待审：批准后才会写回第 %d 章的“%s”字段" % (chapter, field)}


def act_open_variants(note=""):
    """开局方案生成（2026-10-19，动笔前定走向）。

    与“多方案对比”（大纲已出、挑节点拼合）的差别：这里在 stage2 **之前**，
    给 N 个结构不同的走向让用户拍板 —— 方向错了的返工最贵，那时全书大纲的钱已烧完。
    产物 `data/outline/open_variants.json` 只是候选，用户选定后才写
    `open_variant_chosen.md`，stage2 会读它。
    """
    from utils import open_variants
    cfg, proj = load_all()
    db = RunDB(ROOT / "logs" / "runs.db")
    try:
        ok, err, payload = open_variants.generate(
            proj, setting_path=str(ROOT / "data" / "setting" / "setting.json"),
            note=note, client=_client_for_env(cfg, "outliner"),
            cfg=cfg, db=db, root=str(ROOT))
        return ok, (payload if ok else err)
    finally:
        db.close()


def act_open_variants_pick(variant_id):
    from utils import open_variants
    ok, msg, rel = open_variants.pick(variant_id, root=str(ROOT))
    return ok, ({"message": msg, "path": rel, "ok": True} if ok else msg)


def act_open_variants_clear():
    from utils import open_variants
    removed = open_variants.clear_chosen(root=str(ROOT))
    return True, {"message": "已放弃选定的开局方案（stage2 回到 user_outline）"
                            if removed else "本来就没有选定方案",
                  "removed": removed, "ok": True}


def act_decompose_profile(path):
    """拆解为结构画像（零 token、不存原文）。"""
    from utils import style_profile as sp
    out = str(ROOT / "materials" / "style_profile.json")
    ok, msg, prof = sp.decompose(path, out_path=out)
    if not ok:
        return False, msg
    return True, {"ok": True, "message": msg,
                  "summary": (prof or {}).get("summary"),
                  "guidance": (prof or {}).get("guidance")}


def act_save_snippets(picks, source=None):
    """保存用户勾选参考片段。声明门在 utils.style_profile.save_snippets 里（单源）。"""
    from utils import style_profile as sp
    ok, msg = sp.save_snippets(picks, root=str(ROOT), source=source or {})
    return ok, ({"ok": True, "message": msg} if ok else msg)


def act_clear_snippets():
    from utils import style_profile as sp
    removed = sp.clear_snippets(root=str(ROOT))
    return True, {"ok": True, "removed": removed,
                  "message": "已删除保存的参考片段" if removed else "本来就没有保存片段"}


def act_set_consent(agreed):
    from utils import style_profile as sp
    st = sp.set_consent(root=str(ROOT), agreed=bool(agreed))
    return True, dict({"ok": True}, **st)


def act_branch_samples(chapter, kind, note):
    """分支样例生成（第 4 件 · 选项可视化）。

    同一章出 2-3 个**方向明显不同**的开头（基调/视角/节奏），让用户在正文动笔前
    先比“同一件事，三种写法”。与定向改写的差别：那个改章大纲的**一个字段**
    （结构层），这个定整章的**写作方向**（基调层）。产物同样**不直接写稿** ——
    选定后走 /outline/sample/submit 落提案，批准才写回。
    """
    from utils import branch_samples
    cfg, _ = load_all()
    db = RunDB(ROOT / "logs" / "runs.db")
    try:
        ok, err, payload = branch_samples.generate_branch_samples(
            chapter, kind=kind, note=note, client=_client_for_env(cfg, "writer"),
            cfg=cfg, db=db, root=str(ROOT))
        return ok, (payload if ok else err)
    finally:
        db.close()


def act_branch_submit(chapter, kind, label, text, why, note, basis=None):
    """把选定的写作方向落成样例类提案（不直接写章大纲 —— 写回归用户批准）。"""
    from utils import branch_samples
    ok, err, rel = branch_samples.submit_chosen(chapter, kind, label, text,
                                                why=why, note=note, root=str(ROOT),
                                                basis=basis)
    if not ok:
        return False, err
    return True, {"proposal": rel,
                  "message": "方向样例已落盘待审：批准后才会进第 %d 章的写作参照" % chapter}


def act_branch_current(chapter):
    """读某章已选定的写作方向（GUI 面板显示“这一章已经选了什么”）。"""
    from utils.chapter_samples import list_samples
    items = list_samples(chapter, root=str(ROOT))
    # 锚点不外漏给前端：只留面板要展示的字段
    return True, {"samples": [{"n": it["n"], "title": it["title"],
                               "body": it["body"],
                               "kind": (it["anchor"] or {}).get("branch_kind") or ""}
                              for it in items]}


def act_paragraph_restore(chapter, paragraph_index, history_id):
    """回退段落到历史版本"""
    import refine_paragraph
    ok, msg = refine_paragraph.restore_paragraph_version(chapter, paragraph_index, history_id,
                                                         root=ROOT)
    return ok, msg


def act_snapshot(label):
    def _fn():
        try:
            snap_mod.snapshot(label or "manual")
            return True, "快照完成: " + (label or "manual")
        except Exception as e:
            return False, type(e).__name__ + ": " + str(e)[:200]
    return _fn


# ---- 审稿→修稿闭环（P0 新增） ----

def act_review_run(stream_job_id=None):
    """执行章节审查。"""
    import chapter_review
    cfg, proj = load_all()
    client = _client_for_env(cfg, "reviewer")

    def _fn():
        ok, msg = chapter_review.run_review(
            scope=None,
            report_path=str(ROOT / "data" / "outline" / "review_report.json"),
            dry_run=False,
            client=client,
        )
        return ok, msg
    return _fn


def act_batch_refine_run(decisions_from_file=True):
    """执行批量精修（决策从 review_report.decisions.json 读取）。"""
    import batch_refine
    cfg, proj = load_all()
    # 与 act_review_run 一致：经 _client_for_env，测试模式（--allow-fake）下走 FakeClient，
    # 否则批量精修会绕过 fake 直连真实 API。
    client = _client_for_env(cfg, "polisher")

    def _fn():
        ok, msg = batch_refine.run_batch_refine(
            report_path=str(ROOT / "data" / "outline" / "review_report.json"),
            decisions_mode="file" if decisions_from_file else "interactive",
            auto_accept=False,
            dry_run=False,
            client=client,
        )
        return ok, msg
    return _fn


def act_auto_rewrite_run(threshold=None, dry_run=False, max_rounds=None, chapters=None):
    """执行质量自评闭环：自动重写 quality<阈值 的章节（P2 方向3）。"""
    import auto_rewrite
    from utils.cost_tracker import CostTracker

    cfg, proj = load_all()
    progress = ProgressManager(ROOT / "data" / "state" / "progress.json")
    client = _client_for_env(cfg, "writer")

    def _fn():
        db, cost, run_id, ok = None, None, None, False
        if not dry_run:
            db = RunDB(ROOT / "logs" / "runs.db")
            budget = cfg.get("budget", {}) or {}
            cost = CostTracker(db, limit_yuan=budget.get("limit_yuan", 300),
                               warn_ratio=budget.get("warn_ratio", 0.7),
                               # token 级熔断与 orchestrator 同源（hermes 下 ¥ 恒 0）
                               token_limit=budget.get("token_limit"))
            run_id = db.start_run(plan_json="auto_rewrite_api")
        try:
            ok, msg, _ = auto_rewrite.run_auto_rewrite(
                cfg, proj, progress, db=db, cost=cost, run_id=run_id,
                threshold=threshold, max_rounds=max_rounds, dry_run=dry_run,
                client=client, chapters=chapters)
        finally:
            if db is not None:
                db.finish_run(run_id, "done" if ok else "failed")
                db.close()
        return ok, msg
    return _fn


def act_appearances_refresh():
    """重算角色出场统计（确定性、零 LLM、零成本）并回传。"""
    import appearances as ap_mod

    def _fn():
        stats, total, new = ap_mod.count_appearances()
        if not stats:
            return False, "未找到角色或章节（先跑 stage3/4）"
        out = ap_mod.write_appearances(stats, total, new)
        ap_mod.print_summary(stats, total, new)
        return True, f"已更新 {out}（{len(stats)} 角色 / {total} 章）"
    return _fn


# ---- 校对（stage 5.5）与文风分析（P1） ----

def act_proofread_run(scope=None, report_path=None,
                      use_llm=False, dry_run=False):
    """执行校对。确定性部分零 token；use_llm=True 时追加 LLM 语义校对。

    `report_path=None` 表示用数据根下的默认报告路径 —— 默认值**不能**写成
    `ROOT / ...` 这种模块级表达式：那时 ROOT 还没被 `--root` 覆盖（默认参数
    在 def 时求值），会把报告写进另一个项目。
    """
    report_path = str(report_path or (ROOT / "data" / "outline" / "proofread_report.json"))
    cfg, _ = load_all()
    # 与其它 LLM 调用点一致：经 _client_for_env，测试模式（--allow-fake）走 FakeClient
    client = _client_for_env(cfg, "checker") if (use_llm and not dry_run) else None

    def _fn():
        return proofread_mod.run_proofread(scope=scope, report_path=report_path,
                                           use_llm=use_llm, dry_run=dry_run, client=client)
    return _fn


def act_style_analyze(body):
    """文风分析：对范文 / 任意文本 / 指定章节抽特征，可选与某章算偏差。

    body:
      source: "reference"（配置的范文）| "path"（任意文件）| "chapter"（data/chapters/*/NN.md）
      path:   source=path 时的文件路径
      n:      source=chapter 时的章号
      scope:  source=chapter 时的目录（raw|checked|refined，默认自动）
      compare: 可选，{scope, n} → 与该章输出对比求偏差
    """
    from utils import style_analyzer as sa

    src = str(body.get("source") or "reference").strip()
    text = ""
    label = ""
    if src == "reference":
        _, proj = load_all()
        ref = ((proj.get("book") or {}).get("style_reference") or "").strip()
        if not ref:
            return {"ok": False, "configured": False, "soft": True,
                    "hint": "未配置 book.style_reference（config/project.yaml）；"
                            "也可用 source=path 直接指定文件"}
        if not Path(ref).exists():
            return {"ok": False, "configured": True, "soft": True,
                    "hint": "范文文件不存在: " + ref}
        # 注意：style_analyzer.load_style_reference 返回的是**风格指令文本**，
        # 这里要的是范文原文（用于抽特征/画图），故直接读文件。
        text = nf_read_text(ref)
        label = ref
    elif src == "path":
        raw = str(body.get("path") or "").strip()
        if not raw:
            return {"ok": False, "error": "source=path 时 path 必填"}
        p = Path(raw)
        # 安全边界：只读，且限制大小，防误选巨型文件
        if not p.exists() or not p.is_file():
            return {"ok": False, "error": "文件不存在: " + raw}
        if p.stat().st_size > 8 * 1024 * 1024:
            return {"ok": False, "error": "文件超过 8MB 上限"}
        # 2026-11-05（试跑第 9 条）：作者选“指定文件”分析失败 —— 实测是
        # 选了 Word 文档：直接按文本读会抛 UnicodeDecodeError，接口 500，
        # 界面上只剩一句英文异常。这里按类型分流，并在不支持时说清怎么办。
        ext = p.suffix.lower()
        if ext == ".docx":
            try:
                from import_docx import extract_text as _docx_text
                text = _docx_text(p)
            except Exception as e:                             # noqa: BLE001
                return {"ok": False,
                        "error": "Word 文档读不出来（%s）：%s；可另存为 .txt / .md 再分析"
                                 % (type(e).__name__, str(e)[:120])}
        elif ext in (".txt", ".md", ".markdown", ".text", ""):
            try:
                text = nf_read_text(p)
            except UnicodeDecodeError:
                return {"ok": False,
                        "error": "这个文件不是纯文本（按 UTF-8/GBK/UTF-16 都解不开）："
                                 "支持 .txt / .md / .docx；从 PDF 复制的请先另存为文本"}
        else:
            return {"ok": False,
                    "error": "不支持的文件类型 %s：只支持 .txt / .md / .docx"
                             "（PDF、.doc 请先导出/另存为文本）" % (ext or "（无扩展名）")}
        label = raw
    elif src == "chapter":
        try:
            n = int(body.get("n"))
        except (TypeError, ValueError):
            return {"ok": False, "error": "source=chapter 时 n 必须为整数"}
        scope = str(body.get("scope") or "").strip()
        cands = ([scope] if scope in ("raw", "checked", "refined")
                 else ["refined", "checked", "raw"])
        found = None
        for sc in cands:
            cand = ROOT / "data" / "chapters" / sc / ("%02d.md" % n)
            if cand.exists():
                found = cand
                break
        if not found:
            return {"ok": False, "error": "第 %d 章产物不存在（先跑 stage4/5/6）" % n}
        text = nf_read_text(found)
        label = str(found)
    else:
        return {"ok": False, "error": "source 只能是 reference / path / chapter"}

    feats = sa.extract_style_features(text)
    payload = {
        "ok": True,
        "source": src,
        "label": label,
        "chars": len(text),
        "features": feats,
        "sufficient": bool(feats),
        "hint": "" if feats else "文本过短（<100 字符），特征不可靠",
    }
    cmp_spec = body.get("compare")
    if isinstance(cmp_spec, dict):
        try:
            cn = int(cmp_spec.get("n"))
        except (TypeError, ValueError):
            payload["drift_error"] = "compare.n 必须为整数"
            return payload
        cscope = str(cmp_spec.get("scope") or "").strip()
        cands = ([cscope] if cscope in ("raw", "checked", "refined")
                 else ["refined", "checked", "raw"])
        cpath = None
        for sc in cands:
            cand = ROOT / "data" / "chapters" / sc / ("%02d.md" % cn)
            if cand.exists():
                cpath = cand
                break
        if not cpath:
            payload["drift_error"] = "对比章节不存在: 第 %d 章" % cn
            return payload
        ctext = nf_read_text(cpath)
        cfeats = sa.extract_style_features(ctext)
        drift = sa.compute_style_drift(feats, cfeats,
                                      threshold=float(cmp_spec.get("threshold") or 0.3))
        payload["drift"] = drift
        payload["drift_chapter"] = str(cpath)
        payload["drift_report"] = sa.format_drift_report(
            drift, title="与《%s》对比（第 %d 章）" % (Path(label).name, cn))
    return payload


# ---- 大纲结构化面板（任务1/2/3/4） ----

#: 整体大纲的正式相对路径。提成常量：`test_root_path_discipline` 判“裸传的
#: 相对数据路径”（函数实参里出现 `data/...` 字面量会被抓 —— 那种地方最容易
#: 绕过 ROOT 的语义），所以字面量只出现在赋值里。
OUTLINE_REL = "data/outline/global.md"
#: 单章大纲的正式相对路径（`%02d` 由章号填）。
CHAPTER_OUTLINE_REL = "data/outline/chapters/%02d.md"


def _outline_write_target(h, stage, rel):
    """大纲类写入的落点：可信 GUI → 正式路径；其余来源 → 产物闸候选区。

    为什么要分叉（2026-11-12）：`/outline/save`、`/outline/chapters/save` 是给界面
    面板用的，但 agent 也能调。产物闸只认作者批过的版本 —— agent 直接写正式路径
    的结果是"原文件被覆盖，而程序不承认这一版"，两头都占坏处。
    非 GUI 来源因此写候选区，与 AGENTS.md 写的"写入沙盒/草稿类，产物自动进入待审"一致。
    返回 `(绝对路径, 是否候选)`。
    """
    from utils.gui_guard import is_trusted_gui
    if is_trusted_gui(h):
        return ROOT / rel, False
    from utils import product_gate as _pg
    return _pg.pending_path(ROOT, stage, rel), True


def _note_author_edit(h, stage, rel):
    """界面亲手写的正式产物 = **作者已批准的那一版**（产物闸，2026-11-12）。

    产物闸只认"批过的 sha"。作者在大纲面板里直接改并保存，比"批准候选"更直接；
    不留痕的话，下一次自任务运行会把它判成"正式路径上有产物但没批过"，
    逼作者去 import_legacy（等于把他的手稿当可疑物）。
    **只在来源是可信 GUI 时留痕**：agent 调同一端点写进来的东西必须仍走候选区。
    """
    try:
        from utils.gui_guard import is_trusted_gui
        if not is_trusted_gui(h):
            return False
        from utils import product_gate as _pg
        return _pg.record_author_write(ROOT, stage, rel, by="gui-edit")
    except Exception:                                        # noqa: BLE001
        return False


def act_outline_save(content, target=None, expected_mtime=None):
    """保存整份大纲：先校验格式完整性，通过才写盘（写前备份）。

    `target` 给了就写那个路径（产物闸候选区用）：不写历史、不碰正式稿，
    校验不过就把刚写的候选删掉。凭空造候选不留痕，正式稿一个字节不动。

    `expected_mtime`（2026-11-20）：界面打开大纲那一刻的盘上指纹。给了且对不上
    → **一个字都不写**，返回 `(False, {"conflict": True, ...})` 让端点回 409。
    为什么必须补：大纲是整份覆盖写，中间被 CLI / 外部 Agent / 另一个窗口改过时，
    无条件保存会把别人的改动整份抹掉，而作者只会看到"我什么都没删，怎么少了一段"。
    与 `/setting/save`、`/chapters/save` 同一套口径；不传 = 老行为（脚本/用例不被拦）。
    """
    import stage2_outline as s2
    import refine_outline as ro
    from utils.file_io import write_text as _wt

    if not isinstance(content, str) or not content.strip():
        return False, "内容为空"
    if len(content.encode("utf-8")) > 2 * 1024 * 1024:
        return False, "内容超过 2MB 上限"

    # 指纹闸：放在**备份之前**。顺序反了会在 history/ 里堆出一串"没发生过的保存"。
    # 候选区写入不校验 —— 候选区本来就不是正式稿，覆盖不丢任何人的东西。
    if expected_mtime is not None and not target:
        _p = Path(GLOBAL)
        _disk = _p.stat().st_mtime if _p.exists() else None
        try:
            _same = (_disk is not None
                     and abs(float(_disk) - float(expected_mtime)) <= 0.001)
        except (TypeError, ValueError):
            return False, "expected_mtime 必须是数字"
        if not _same:
            return False, {
                "conflict": True,
                "error": "盘上大纲已被改过（外部 Agent / 另一个窗口 / CLI），本次未写入",
                "mtime": _disk,
                "hint": "点“刷新”看盘上版本，再决定要不要保存",
            }

    if target:
        dest = Path(target)
        dest.parent.mkdir(parents=True, exist_ok=True)
        _wt(str(dest), content)
        ok, errors = s2.check_global_outline(str(dest))
        if not ok:
            try:
                dest.unlink()
            except OSError:
                pass
            return False, "格式校验失败，未写入候选区: " + "; ".join(errors)
        return True, {"candidate": str(dest),
                      "message": "已写入候选区 —— 你在界面上批准后才会换进大纲"}

    version = ro.next_version(HISTORY_DIR)
    backup = ro.backup_current(GLOBAL, HISTORY_DIR, version)
    _wt(GLOBAL, content)
    ok, errors = s2.check_global_outline(GLOBAL)
    if not ok:
        # 校验失败：回滚到备份（A2 红线：不满足格式即拒绝保存）
        import shutil as _sh
        _sh.copy2(backup, GLOBAL)
        return False, "格式校验失败，已拒绝保存并回滚: " + "; ".join(errors)

    from utils import outline_panel as op
    return True, {"version": version, "backup": str(backup),
                  "structure": op.build_structure()}


def act_outline_restore(version):
    """把某历史版本恢复到 global.md（写前备份当前版）。"""
    import shutil as _sh
    from utils import outline_panel as op
    import refine_outline as ro

    src = op.resolve_version(version)
    if not src:
        return False, "版本不存在: " + str(version)
    if not Path(GLOBAL).exists():
        return False, "当前无 global.md"
    new_v = ro.next_version(HISTORY_DIR)
    _sh.copy2(GLOBAL, Path(HISTORY_DIR) / ("global_v%d.md" % new_v))
    _sh.copy2(src, GLOBAL)
    return True, {"restored": src.name, "saved_current_as": new_v,
                  "structure": op.build_structure()}


def act_outline_refine_node(node_id, feedback, dry_run=False):
    """节点级 AI 精修（任务2）。"""
    from utils import outline_panel as op
    cfg, proj = load_all()
    return op.apply_node_refine(cfg, proj, node_id, feedback,
                                client=_client_for_env(cfg, "default"),
                                dry_run=dry_run)


def act_outline_undo():
    """撤销上一次节点精修（从 history 最新版本恢复）。"""
    from utils import outline_panel as op
    ok, res = op.undo_last_refine()
    if not ok:
        return False, res
    return True, {"undo": res, "structure": op.build_structure()}


def act_outline_compose(selections, act_source, cleanup=True):
    """拼合多方案（任务3）。"""
    from utils import outline_panel as op
    ok, res = op.compose_from_drafts(selections, act_source=act_source)
    if not ok:
        return False, res
    if cleanup:
        op.cleanup_drafts()
    return True, res


def act_outline_drafts_cleanup():
    from utils import outline_panel as op
    removed = op.cleanup_drafts()
    return True, {"removed": removed}


def act_stage2_run_multi(count=3, interval=2.0):
    """阶段2 多方案生成（任务3）：串行生成 N 份 draft，**全程不触碰 global.md**。

    做法：把任务模板里的输出路径 {{path_global_outline}} 逐份指向独立的 draft 文件，
    因此模型的产物直接落盘到 data/outline/global_draft_N.md，原始 global.md 原封不动。

    逐版进度（I-2，2026-11-03）：每份开始/完成都写进 `JOBS[job_id]["progress"]`，
    前端据此显示“第 2/3 版生成中 · 已完成 1 版”。此前只有 state=running ——
    作者原话：“不知道在跑、不知道做到哪”。
    """
    import stage2_outline as s2
    import outline_review as ov

    def _note(**kw):
        """把进度写进当前 job（拿不到 job 就静默：CLI 直调也有意义）。"""
        jid = CURRENT.get("id")
        if not jid or jid not in JOBS:
            return
        with LOCK:
            prog = JOBS[jid].setdefault("progress", {})
            prog.update(kw)
            prog["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")

    def _fn():
        cfg, proj = load_all()
        client = _client_for_env(cfg, "default")
        drafts = []
        _note(phase="start", index=0, count=count, done=[], latest=None,
              message="准备生成 %d 版" % count)
        for i in range(1, count + 1):
            draft = ROOT / "data" / "outline" / ("global_draft_%d.md" % i)
            try:
                draft.unlink()
            except OSError:
                pass
            _note(phase="running", index=i, count=count, done=[d["id"] for d in drafts],
                  message="正在生成第 %d / %d 版" % (i, count))
            # 关键：把输出路径改指到 draft 文件，模型产物不会覆盖 global.md
            body = s2.build_task(cfg, proj).replace(
                str(Path(GLOBAL).resolve()), str(draft.resolve()))
            task = client.write_task(str(ROOT / "data" / "state" / "tasks"),
                                     "stage2_global_outline.md", body)
            result = client.run_task(task)
            if result.get("exit_code") != 0:
                _note(phase="failed", index=i, count=count,
                      done=[d["id"] for d in drafts],
                      message="第 %d 版生成失败（已完成的 %d 版保留）" % (i, len(drafts)))
                return False, "第 %d 份方案生成失败" % i
            if not draft.exists():
                _note(phase="failed", index=i, count=count,
                      done=[d["id"] for d in drafts],
                      message="第 %d 版没有产出文件" % i)
                return False, "第 %d 份方案未产出 %s" % (i, draft.name)
            tmp = draft.read_text(encoding="utf-8")
            ok, errors = _check_text(tmp)
            rv = ov.review(str(draft), str(ROOT / "data" / "setting" / "setting.json"))
            item = {
                "id": i, "name": draft.name,
                "summary": rv.get("summary", {}),
                "issues": rv.get("issues", []),
                "valid": ok, "errors": errors,
            }
            drafts.append(item)
            _note(phase="running", index=i, count=count,
                  done=[d["id"] for d in drafts],
                  latest={"id": i, "summary": rv.get("summary", {}),
                          "chars": len(tmp), "valid": ok},
                  message="第 %d / %d 版已生成" % (i, count))
            if i < count:
                time.sleep(interval)          # 串行 + 间隔，避免限流
        _note(phase="done", index=count, count=count,
              done=[d["id"] for d in drafts], message="%d 版全部生成" % len(drafts))
        return True, {"drafts": drafts, "count": len(drafts)}

    return _fn


def _check_text(text):
    """对内存文本做结构校验（复用 check_global_outline 的规则）。"""
    import stage2_outline as s2
    errors = []
    for sec in s2.REQUIRED_SECTIONS:
        if not re.search(rf"^##\s*{sec}", text, re.M):
            errors.append("缺少章节: ## " + sec)
    if len(re.findall(r"^##\s*关键节点", text, re.M)) == 0:
        errors.append("缺少 ## 关键节点")
    m = re.search(r"^##\s*预计章节数\s*\n\s*(\d+)", text, re.M)
    if not m or int(m.group(1)) <= 0:
        errors.append("缺少有效的 ## 预计章节数")
    return (not errors), errors


class Handler(BaseHTTPRequestHandler):
    server_version = "NovelForgeAPI/0.2"

    # 仅本机来源（Electron file:// 与本地预览端口）；不开放 *，避免暴露给任意网页
    ALLOW_ORIGIN_RE = re.compile(r"^(https?://(127\.0\.0\.1|localhost)(:\d+)?|file://.*|null)$")

    def _cors(self):
        """本机来源放行 CORS（GUI 从 file:// 或本地预览端口访问 API 时必需）。"""
        origin = self.headers.get("Origin") or ""
        if origin and self.ALLOW_ORIGIN_RE.match(origin):
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        elif not origin:
            self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        # 2026-09-29：Allow-Headers 必须包含前端**每次都发**的 `X-Mofang-Source`
        # （App.vue 的 api() 固定带它，用于审计与 Agent 模式判定）。
        # 少写它的后果是**预检必然失败**：非简单请求头会触发 OPTIONS 预检，
        # 预检响应没列出该头 → 浏览器直接拦掉真实请求，前端只看到 "Failed to fetch"。
        # 真机视觉验收（tests/e2e/e2e_ux_verify.py）首次跑通时就卡在这里：
        # 页面加载 200、JS/CSS 都到位，但 /state 等全部 CORS 被拒 → 组件渲染为 0 个。
        # 安全性不受影响：Allow-Origin 仍只放行本机来源（见上方 ALLOW_ORIGIN_RE），
        # 外部站点拿不到 Access-Control-Allow-Origin，加不加这个头都读不到响应。
        # X-Mofang-Token（2026-10-06 GUI 来源双因子）同理必须列出，漏写即预检失败。
        self.send_header("Access-Control-Allow-Headers",
                         "Content-Type, X-Mofang-Source, X-Mofang-Token")
        self.send_header("Access-Control-Max-Age", "600")

    def do_OPTIONS(self):
        """CORS 预检。"""
        self.send_response(204)
        self._cors()
        self.send_header("Content-Length", "0")
        self.end_headers()

    # ---- 基础设施 ----
    def _send(self, code, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self._cors()
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):  # 静默默认日志
        pass

    def _query(self):
        """解析 URL 查询串（GET /prompts/get?name=xxx）。"""
        if "?" in self.path:
            return parse_qs(self.path.split("?", 1)[1])
        return {}

    def _body(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = 0
        if n <= 0:
            return {}
        raw = self.rfile.read(n)
        try:
            return json.loads(raw.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            return {}

    # ---- SSE 流式输出 ----
    def _stream_sse(self, job_id):
        """SSE 端点：流式推送 token。"""
        with STREAMERS_LOCK:
            streamer = STREAMERS.get(job_id)

        if not streamer:
            self._send(404, {"error": "stream not found: " + job_id})
            return

        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self._cors()
        self.end_headers()

        q = streamer["queue"]
        try:
            while True:
                try:
                    event = q.get(timeout=25)
                    data = json.dumps(event, ensure_ascii=False)
                    self.wfile.write(b"data: " + data.encode("utf-8") + b"\n\n")
                    self.wfile.flush()
                    if event.get("type") == "done":
                        break
                except queue.Empty:
                    # 保活注释
                    self.wfile.write(b": keepalive\n\n")
                    self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            # 清理 streamer
            with STREAMERS_LOCK:
                STREAMERS.pop(job_id, None)

    # ---- GET ----
    def do_GET(self):
        """GET 入口：整条分发链包一层兜底。

        ⚠️ 任何 handler 抛的异常若直接冒泡出本方法，socketserver 会**直接断连** ——
        客户端既拿不到 400 也拿不到 500，只表现为"请求挂起 / 连接被重置"，
        极难排查（POST 侧一直有 try 兜底，GET 侧此前漏了）。

        实测触发点：`GET /chapters/paragraphs?n=abc` —— 域模块里的 `int(qs[...])`
        写在 try 之外，非法参数直接抛 ValueError。修这一处只是治标，包兜底才治本：
        以后任何 handler 的意外异常都会变成一条可读的 500 响应 + 服务端日志。
        """
        try:
            self._do_GET_raw()
        except Exception as e:                              # noqa: BLE001
            msg = f"{type(e).__name__}: {e}"
            print(("[nf_api] do_GET 未捕获异常（已兜底为 500）: " + msg)[:300])
            try:
                self._send(500, {"error": msg[:200]})
            except Exception:                               # noqa: BLE001
                pass

    def _do_GET_raw(self):
        p = norm_path(self)

        # ---- 许可协议总闸（2026-11-18，最先判）----
        # 未确认时只放行探活与状态查询：前端要靠 /license 才能把强制弹窗画出来。
        # 其余一律 403，且**不区分来源** —— 外部 Agent 与 GUI 一视同仁：
        # "还没被授权使用"不是权限问题，是使用前提。
        if p not in LICENSE_OPEN_GET and not license_state().get("acked"):
            self._send(403, license_block_payload())
            return

        if p == "/license":
            # 状态查询本身也要能回答"为什么被锁"：带上 required/stale/ack 原文。
            self._send(*_dom(dom_license_gate.handle_license_get(self)))
            return

        # 施工权状态（2026-11-02，P5 · L-5）：界面必须自己说出"锁在谁手里"。
        # 只读、不设副作用 —— 状态由锁文件本身决定，不另存一份内存变量
        # （另存就会出现"界面说在你手里、实际锁还在 AI 那"的分裂）。
        if p == "/pipeline/finish_chapter":
            from utils import pause_flag
            self._send(200, {"ok": True, "on": pause_flag.is_requested(root=ROOT)})
            return
        if p == "/intervene/history":
            # 裁定账本（2026-11-08，竞品三路之三）：每次插话/被取走都留一条，
            # 用完即删的指令也有痕迹可回放。
            from utils import intervene as _iv_mod
            q = self._query()
            try:
                lim = int((q.get("limit") or ["30"])[0])
            except (TypeError, ValueError):
                lim = 30
            self._send(200, {"ok": True, "items": _iv_mod.history(root=ROOT, limit=lim)})
            return
        if p == "/intervene":
            # 界面显示"有没有待用的插话"（零 token，只读一个 json）
            from utils import intervene as _iv_mod
            _d = _iv_mod.read(root=ROOT)
            self._send(200, {"ok": True, "pending": _d,
                             "has_pending": bool(_d)})
            return
        if p == "/lock":
            trusted = agent_guard.is_trusted_gui(self.headers)
            st = lock_guard.lock_status(str(_run_lock_path()))
            st["can_takeover"] = bool(trusted)
            self._send(200, st)
            return

        # SSE 流式端点
        if p.startswith("/stream/"):
            job_id = p[len("/stream/"):]
            self._stream_sse(job_id)
            return

        elif p == "/health":
            # 实现已迁至 nf_api_domains.project（P2 拆分）；此处只做转发。
            self._send(*_dom(dom_project.handle_health(self)))
        elif p == "/state":
            # 实现已迁至 nf_api_domains.project（P2 拆分）；此处只做转发。
            self._send(*_dom(dom_project.handle_state(self)))
        elif p == "/engine/check":
            # 引擎自检（2026-11-25）：配置写的什么 / 还在不在支持范围 / DSH 找不找得到
            self._send(*_dom(dom_project.handle_engine_check(self)))
        elif p == "/dsh/diagnose":
            # DSH 三端诊断（2026-11-26）：只读 app.asar / profile / 插件版本与 compat 表
            self._send(*_dom(dom_dsh_diag.handle_dsh_diagnose(self)))
        elif p == "/onboarding/status":
            # 新手序列引导（I-1）：下一步该点哪里 + 每步判据（零 token）
            self._send(*_dom(dom_onboarding.handle_onboarding_status(self)))
        elif p == "/costs":
            rows = []
            db_path = ROOT / "logs" / "runs.db"
            if db_path.exists():
                db = RunDB(db_path)
                try:
                    cols = ("id", "run_id", "stage", "chapter", "model", "tokens_in",
                            "tokens_out", "cost_yuan", "called_at", "estimated")
                    rows = [dict(zip(cols, r)) for r in db.conn.execute(
                        "SELECT id, run_id, stage, chapter, model, tokens_in, tokens_out,"
                        " cost_yuan, called_at, estimated FROM cost_log ORDER BY id DESC LIMIT 100")]
                finally:
                    db.close()
            self._send(200, {"entries": rows})
        elif p == "/costs/summary":
            # 实现已迁至 nf_api_domains.misc（P2 拆分）；此处只做转发。
            self._send(*_dom(dom_misc.handle_costs_summary(self)))
        elif p == "/costs/overview":
            # 用量总览（2026-11-28）：按日聚合 + 本期进度 + 预测。
            self._send(*_dom(dom_misc.handle_costs_overview(self)))
        elif p == "/whoami":
            # 服务端认为“你是谁”（三种拒因 + 来源声明 + 引擎）；不含令牌值。
            self._send(*_dom(dom_project.handle_whoami(self)))
        elif p == "/env/open":
            # 实现已迁至 nf_api_domains.misc（P2 拆分）；此处只做转发。
            self._send(*_dom(dom_misc.handle_env_open(self)))
        elif p == "/batch_refine/progress":
            # 实现已迁至 nf_api_domains.misc（P2 拆分）；此处只做转发。
            self._send(*_dom(dom_misc.handle_batch_refine_progress(self)))
        elif p == "/outline/drafts":
            # 实现已迁至 nf_api_domains.outline（P2 拆分）；此处只做转发。
            self._send(*_dom(dom_outline.handle_outline_drafts(self)))
        elif p == "/outline/variants":
            # 开局方案列表（2026-10-19）：动笔前定走向，选中后注入 stage2。
            self._send(*_dom(dom_outline.handle_open_variants_get(self)))
        elif p == "/outline/diff":
            # 实现已迁至 nf_api_domains.outline（P2 拆分）；此处只做转发。
            self._send(*_dom(dom_outline.handle_outline_diff(self)))
        elif p == "/outline/history":
            # 实现已迁至 nf_api_domains.outline（P2 拆分）；此处只做转发。
            self._send(*_dom(dom_outline.handle_outline_history(self)))
        elif p == "/outline/structure":
            # 实现已迁至 nf_api_domains.outline（P2 拆分）；此处只做转发。
            self._send(*_dom(dom_outline.handle_outline_structure(self)))
        elif p == "/outline/trend":
            # 迭代趋势 + 上一版对比 + 收敛判断（确定性，零 token）。
            # 与 /outline/diff 互补：diff 是“哪几行变了”，trend 是“每轮有没有实质进展”。
            self._send(*_dom(dom_outline.handle_outline_trend(self)))
        elif p == "/outline/advise":
            # 开工方向建议：候选方案 + 依据 + 可执行 next_step（确定性，零 token）。
            # trend 说“有没有进展”，advise 说“接下来能做什么”。
            self._send(*_dom(dom_outline.handle_outline_advise(self)))
        elif p == "/outline/compass":
            # 指南针读侧：全书终局方向 + 活跃长线（≤5）+ 规模估计。没设 → exists:false。
            self._send(*_dom(dom_outline.handle_compass_get(self)))
        elif p == "/outline/segments":
            # 丙4 分段审阅（读侧）：分段清单 + 每段正文 + 放行判据回显。
            self._send(*_dom(dom_segments.handle_segments_get(self)))
        elif p == "/sandbox/queue":
            # 沙盒产物审核队列（待审/已通过/已驳回 + 孤儿检测）。
            self._send(*_dom(dom_outline.handle_sandbox_queue(self)))
        elif p == "/outline/discussions":
            # 讨论提案队列（P0-1 落地协议：agent 可提案、不可自批）。
            self._send(*_dom(dom_discuss.handle_discussions(self)))
        elif p == "/outline/discussion/brief":
            # 打包“讨论第 N 章”的自包含任务书（只读，供复制给外部 Agent）。
            self._send(*_dom(dom_discuss.handle_discussion_brief(self)))
        elif p == "/discuss/list":
            # 讨论件（2026-11-03）：讨论的产物是一份会传导到写作的数据，不是聊天记录。
            self._send(*_dom(dom_thread.handle_discuss_list(self)))
        elif p == "/lookup":
            # 资料检索（2026-11-03）：摘要索引 + 按需读全文，替代"全量塞提示词"。
            self._send(*_dom(dom_lookup.handle_lookup(self)))
        elif p == "/canon/ask":
            # 考据问答（2026-12-06）：只答本书文本里写没写过，带章/行/原句；没写就说没写。
            self._send(*_dom(dom_canon_qa.handle_canon_ask(self)))
        elif p == "/canon/entities":
            # 正文专名对账（2026-12-06）：正文在用、设定里没有的名字（只读，只报不改）。
            self._send(*_dom(dom_canon_qa.handle_canon_entities(self)))
        elif p == "/rewrite/audit":
            # 改稿前后对比（2026-12-06）：从作者自己的删改反推写作判据；只读、只读工作区内文件。
            self._send(*_dom(dom_rw_audit.handle_rewrite_audit(self)))
        elif p == "/config/punct_fix":
            # 成品标点修复开关（2026-12-06）：读配置。
            self._send(*_dom(dom_punct_fix.handle_punct_fix_get(self)))
        elif p == "/config/book_fields":
            # 书名/题材/章数随时可改（2026-12-06）：原来只有首启向导能写，等于一次写死。
            self._send(*_dom(dom_book_fields.handle_book_fields_get(self)))
        elif p == "/notes/list":
            self._send(*_dom(dom_lookup.handle_notes_list(self)))
        elif p == "/rewrite/studio/list":
            self._send(*_dom(dom_studio.handle_rewrite_studio_list(self)))
        elif p == "/review/semantic/list":
            self._send(*_dom(dom_semrev.handle_review_semantic_list(self)))
        elif p == "/discuss/entry":
            # 条目级讨论（2026-11-05，试跑第 16 条）：素材/设定条目上的商量
            self._send(*_dom(dom_discuss.handle_entry_discuss_list(self)))
        elif p == "/discuss/read":
            self._send(*_dom(dom_thread.handle_discuss_read(self)))
        elif p == "/discuss/actions":
            # AI 说的"该改哪里"（C5/C14，2026-11-16）：本轮建议 + 锚点体检，只读。
            # 建议不会自己动手 —— 正文要作者点"采用"才换。
            self._send(*_dom(dom_thread.handle_discuss_actions(self)))
        elif p == "/discuss/evidence-report":
            # 讨论引文逐条核验（2026-12-22，只读）：不阻断/不丢弃，只给逐条 verified 状态。
            self._send(*_dom(dom_thread.handle_discuss_evidence_report(self)))
        elif p == "/critique/map":
            # 批评账（2026-12-22）：四账合并的依据；读侧不设闸。
            self._send(*_dom(dom_critique.handle_critique_map(self)))
        elif p == "/critique/map_html":
            # 批评地图只读快照（2026-12-23）：把 IBIS 三层摊成自包含 HTML。
            self._send(*_dom(dom_critique.handle_critique_map_html(self)))
        elif p == "/critique/anchors":
            # 原句锚点复验（路线 C，只读）：面板手动触发，不进写作同步路径。
            self._send(*_dom(dom_critique.handle_critique_anchors(self)))
        elif p == "/critique/prompt":
            # 四账合并注入块预览（只读）。
            self._send(*_dom(dom_critique.handle_critique_prompt(self)))
        elif p == "/outline/discussion/draft":
            # 提案全文预览（批准前必须看 diff，否则又是盲签）。
            self._send(*_dom(dom_discuss.handle_discussion_draft(self)))
        elif p == "/sandbox/file":
            # 沙盒产物只读预览（审核“通过”前必须能看清真实内容，否则是盲签）。
            self._send(*_dom(dom_sandbox.handle_sandbox_file(self)))
        elif p == "/writeback/state":
            # 成品回写（2026-12-27）：批次列表 + 当前批次（只读）。
            self._send(*_dom(dom_writeback.handle_writeback_state(self)))
        elif p == "/writeback/preview":
            # 成品回写（2026-12-31）：起批前的只读路径预检（不写盘 / 不调模型）。
            self._send(*_dom(dom_writeback.handle_writeback_preview(self)))
        elif p == "/writeback/queue":
            # 三栏审稿视图：批次 + 草稿正文 + 与现库差异（只读）。
            self._send(*_dom(dom_writeback.handle_writeback_queue(self)))
        elif p == "/writeback/vault/reference":
            # 审稿右栏：同类别已有 + 索引页 + 现库词条（只读）。
            self._send(*_dom(dom_writeback.handle_writeback_vault_ref(self)))
        elif p == "/writeback/vault/search":
            # 全库只读搜索（跳过隐藏/模板/沙盒目录）。
            self._send(*_dom(dom_writeback.handle_writeback_vault_search(self)))
        elif p == "/writeback/vault/page":
            # 只读打开库内一页（双链/索引页跳转用）。
            self._send(*_dom(dom_writeback.handle_writeback_vault_page(self)))
        elif p == "/writeback/vault/resolve":
            # 把 [[目标]] 解析成库内页面（按文件名/标题/别名；只读）。
            self._send(*_dom(dom_writeback.handle_writeback_vault_resolve(self)))
        elif p == "/factory/list":
            # 出厂内容盘点（清单 + 样例逐字节命中）；只读，实现在域模块。
            self._send(*_dom(dom_factory.handle_factory_list(self)))
        elif p == "/plan/stats":
            # 规划四态状态机（丙0）统计（只读）
            self._send(*_dom(dom_plan.handle_stats(self)))
        elif p == "/plan/list":
            # 规划四态状态机（丙0）列表（只读）
            self._send(*_dom(dom_plan.handle_list(self)))
        elif p == "/plan/get":
            # 规划四态状态机（丙0）单条查询（只读）
            self._send(*_dom(dom_plan.handle_get(self)))
        elif p == "/ask/pending":
            # 待回答的问题（界面轮询）
            self._send(*_dom(dom_ask.handle_ask_pending(self)))
        elif p == "/ask/answers":
            # **已回答**的问题（Agent 读；pending 不给，未回答 ≠ 同意）
            self._send(*_dom(dom_ask.handle_ask_answers(self)))
        elif p == "/review/decisions":
            # 实现已迁至 nf_api_domains.runtime（P2 拆分）；此处只做转发。
            self._send(*_dom(dom_runtime.handle_review_decisions(self)))
        elif p == "/review/three_state":
            # 三份稿对照（零 token 只读）：原稿 → 检查稿 → 润色稿，哪一段在哪一步被删。
            self._send(*_dom(dom_runtime.handle_three_state(self)))
        elif p == "/review/chapter_function":
            # 章职能核查（零 token 只读）：这一章有没有兑现章大纲写的事，不给分。
            self._send(*_dom(dom_runtime.handle_chapter_function(self)))
        elif p == "/review/unreadable":
            # 读不通的句子（零 token 只读）：句法层的结构缺件，只报不改。
            self._send(*_dom(dom_runtime.handle_review_unreadable(self)))
        elif p == "/review/report":
            # 实现已迁至 nf_api_domains.runtime（P2 拆分）；此处只做转发。
            self._send(*_dom(dom_runtime.handle_review_report(self)))
        elif p == "/handoff/index":
            # 接手索引 L1（不含正文）；M8 拍板：新会话先读这一层。
            self._send(*_dom(dom_runtime.handle_handoff_index(self)))
        elif p.startswith("/jobs/"):
            # 实现已迁至 nf_api_domains.runtime（P2 拆分）；此处只做转发。
            self._send(*_dom(dom_runtime.handle_jobs(self)))
        elif p == "/project/status":
            # 实现已迁至 nf_api_domains.project（P2 拆分）；此处只做转发。
            self._send(*_dom(dom_project.handle_project_status(self)))
        elif p == "/project/list":
            # 实现已迁至 nf_api_domains.project（P2 拆分）；此处只做转发。
            self._send(*_dom(dom_project.handle_project_list(self)))
        elif p == "/project/archive/tree":
            # 归档内容清单（只读）；实现在域模块，这里只转发。
            self._send(*_dom(dom_project.handle_archive_tree(self)))
        elif p == "/project/archive/file":
            # 归档内单文件预览（只读）；实现在域模块，这里只转发。
            self._send(*_dom(dom_project.handle_archive_file(self)))
        elif p == "/prompts/get" or p.startswith("/prompts/get/"):
            # 实现已迁至 nf_api_domains.runtime（P2 拆分）；此处只做转发。
            self._send(*_dom(dom_runtime.handle_prompts_get(self)))
        elif p == "/prompts/list":
            # 实现已迁至 nf_api_domains.runtime（P2 拆分）；此处只做转发。
            self._send(*_dom(dom_runtime.handle_prompts_list(self)))
        elif p == "/prompts/factory":
            # 出厂副本盘点（哪些模板有保底、与当前是否一致）；只读。
            self._send(*_dom(dom_runtime.handle_prompts_factory_info(self)))
        elif p == "/config/project":
            # 实现已迁至 nf_api_domains.project（P2 拆分）；此处只做转发。
            self._send(*_dom(dom_project.handle_config_project(self)))
        elif p == "/config/style_notes":
            # 实现已迁至 nf_api_domains.project（P2 拆分）；此处只做转发。
            self._send(*_dom(dom_project.handle_config_style_notes(self)))
        elif p == "/config/form":
            # 文体（2026-10-20）：决定哪些判据适用。GUI 下拉的唯一数据源。
            self._send(*_dom(dom_project.handle_config_form(self)))
        elif p == "/config/style_reference":
            # 范文正文（GUI 粘贴窗口的数据源）：路径取 book.style_reference，
            # 未配置时用默认 materials/style_sample.md。
            self._send(*_dom(dom_project.handle_config_style_reference(self)))
        elif p == "/style/sample_consent":
            # 样例稿使用声明的同意状态（2026-10-29）：范文框据此决定是否先弹声明。
            self._send(*_dom(dom_project.handle_style_sample_consent(self)))
        elif p == "/config/style_rule":
            # 文风规格（R22 拆锁）：默认不注入，作者显式选才注入
            self._send(*_dom(dom_project.handle_config_style_rule(self)))
        elif p == "/config/word_template":
            # Word 成品模板清单 + 当前值（件五 GUI 入口）。
            self._send(*_dom(dom_project.handle_config_word_template(self)))
        elif p == "/config/agent_mode":
            # Agent 模式开关读取（config/system.yaml 的 gates.agent_mode）。
            self._send(*_dom(dom_project.handle_config_agent_mode(self)))
        elif p == "/config/agent_spend":
            # 外部 Agent 花销授权状态（C5）：读**永不拦** —— Agent 该知道还剩几次。
            self._send(*_dom(dom_project.handle_config_agent_spend_get(self)))
        elif p == "/agent/permissions":
            # Agent 模式权限清单（只读）：把后端权威名单 FORBIDDEN_IN_AGENT_MODE
            # 交给前端渲染，消除“客户端里分不清哪些走 Agent”的混乱（2026-10-24）。
            self._send(*_dom(dom_project.handle_agent_permissions(self)))
        elif p == "/config/token_limit":
            # token 级熔断阈值读取（budget.token_limit）+ 出厂预设 + 合法区间。
            self._send(*_dom(dom_project.handle_config_token_limit(self)))
        elif p == "/config/target_words":
            # 单章字数区间读取（chapter.target_words）+ 出厂预设 + 合法区间。
            self._send(*_dom(dom_project.handle_config_target_words(self)))
        elif p == "/config/discuss":
            # 讨论轮设置读取（discuss.ai_proactive / session_keep，2026-11-16）。
            self._send(*_dom(dom_project.handle_config_discuss(self)))
        elif p == "/config/enhanced_mode":
            # 加强模式开关（chapter.enhanced_mode）。域模块里早就注册了
            # ROUTES 条目，但**分发器这里一直漏着** → 真机 404，
            # 设置页的“加强模式”永远显示读取失败（2026-11-16 真机验收发现）。
            self._send(*_dom(dom_project.handle_config_enhanced_mode(self)))
        elif p == "/config/approval_gates":
            # 审批门读取（gates.require_approval）：哪些阶段停下来等确认（2026-11-08）。
            self._send(*_dom(dom_project.handle_config_approval_gates(self)))
        elif p == "/config/wordlists":
            # 词表读取（B1）：病灶词 / 合规词两份自定义表的原文 + 生效档位。
            self._send(*_dom(dom_project.handle_config_wordlists(self)))
        elif p == "/config/best_of_n":
            # 多写几版（B2）：当前档位 + 允许档位 + 代价说明。
            self._send(*_dom(dom_project.handle_config_best_of_n(self)))
        elif p == "/config/book_target_words":
            # 全书目标字数（book.target_words）+ 与章数/单章区间的推算关系。
            self._send(*_dom(dom_project.handle_book_target_words(self)))
        elif p == "/config/title_format":
            # 章标题格式读取（chapter.title_format）。用户第 12 条要求格式可自定义。
            self._send(*_dom(dom_project.handle_config_title_format(self)))
        elif p == "/config/vault":
            # 库路径现状（含来源 / 篇数 / 是否像 Obsidian 库）
            self._send(*_dom(dom_project.handle_config_vault_get(self)))
        elif p == "/config/vaults/scan":
            # 多库体检：每库篇数 + 同名冲突 + 失效目录（零 token）
            self._send(*_dom(dom_project.handle_config_vaults_scan(self)))
        elif p == "/config/vaults":
            # 已知库列表（多库：当前库 + 已启用库一起读；这里含启用状态与模型）
            self._send(*_dom(dom_project.handle_config_vaults_get(self)))
        elif p == "/config/vault_probe":
            # 给 AI 的扫描证据包（目录/篇数/样本文件名/首行）——AI 提案、作者拍板
            self._send(*_dom(dom_vprobe.handle_config_vault_probe(self)))
        elif p == "/config/vault_dirs":
            # 设定目录映射的候选清单（目录名取自用户库本身，2026-11-03）
            self._send(*_dom(dom_vdirs.handle_config_vault_dirs(self)))
        elif p == "/config/vault_scan":
            # 知识库扫描面（顶层目录 + 篇数 + 是否排除）—— 目录名取自用户库本身。
            self._send(*_dom(dom_project.handle_config_vault_scan(self)))
        elif p == "/config/writing_presets":
            # 写作预设清单 + 当前生效值 + 切换历史（只读）。
            self._send(*_dom(dom_project.handle_writing_presets_get(self)))
        elif p == "/writing_rules":
            # 作品级写作约束（M12）：每本书一份，空文件不注入（零 token）。
            self._send(*_dom(dom_project.handle_writing_rules(self)))
        elif p == "/skills":
            # 作者导入的写法（materials/skills/）：现扫磁盘，零 token。
            self._send(*_dom(dom_project.handle_skills(self)))
        elif p == "/skills/detail":
            # 单份全文（装前必须给作者看一遍；未确认不注入）。
            self._send(*_dom(dom_project.handle_skill_detail(self)))
        elif p == "/exports/history":
            # 最近导出（盘上事实：output/ 里实际有什么）—— 2026-10-26 用户第 10 条：
            # 阶段 8 由 orchestrator 跑、不经导出面板，前端内存记录永远空。
            self._send(*_dom(dom_post_misc.handle_exports_history(self)))
        elif p == "/factory/presets":
            # 出厂预设清单（只读）：首跑向导“选预设”用。
            self._send(*_dom(dom_project.handle_factory_presets_list(self)))
        elif p == "/factory/project":
            # 当前工作区是否出厂测试项目 + 一键还原预览（只读）。
            self._send(*_dom(dom_factory.handle_factory_project(self)))
        elif p == "/materials/list":
            # 实现已迁至 nf_api_domains.materials（P2 拆分）；此处只做转发。
            self._send(*_dom(dom_materials.handle_materials_list(self)))
        elif p == "/briefing/questionnaire":
            # 写前问询台：题面（三层 / 每题带验收判据）。零 token、只读。
            self._send(*_dom(dom_briefing.handle_questionnaire(self)))
        elif p == "/briefing/spec":
            # 当前规格书（还没答 = exists:false，不是 404）
            self._send(*_dom(dom_briefing.handle_spec_get(self)))
        elif p == "/briefing/preview":
            # 规格书正文（.md，人读）+ 映射摘要。看一眼不该产生写动作。
            self._send(*_dom(dom_briefing.handle_spec_preview(self)))
        elif p == "/qa/list":
            # 写作讨论问答：列出一卷卷问答（只读；scope=book|general）
            self._send(*_dom(dom_qa.handle_qa_list(self)))
        elif p == "/qa/read":
            # 写作讨论问答：读一卷（题面 + 每题答案/历史 + summary；只读）
            self._send(*_dom(dom_qa.handle_qa_read(self)))
        elif p == "/canon/ledger":
            # 写前裁定卡 + 事实台账：读（只读；?chapter=N）
            self._send(*_dom(dom_canon_ledger.handle_canon_ledger(self)))
        elif p == "/canon/provenance":
            # 逐句来源标签（P0-3 第二刀）：只读；?chapter=N
            self._send(*_dom(dom_canon_ledger.handle_canon_provenance(self)))
        elif p == "/canon/anchor/actions":
            # 锚点动作回执列表（P0-3 第三刀）：只读；?chapter=N
            self._send(*_dom(dom_canon_ledger.handle_canon_anchor_actions(self)))
        elif p == "/canon/lock/authorizations":
            # 锁定句授权账（P0-3 第四刀）：只读；?chapter=N
            self._send(*_dom(dom_canon_ledger.handle_canon_lock_authorizations(self)))
        elif p == "/canon/anchors":
            # 回归锚清单（P0-3 第六刀界面录入）：只读
            self._send(*_dom(dom_canon_ledger.handle_canon_anchors(self)))
        elif p == "/vault/plan":
            # 存量库盘点（只读）：资料 / 元文件 / 重复 / 同名冲突。不写任何文件。
            self._send(*_dom(dom_vault_tools.handle_vault_plan(self)))
        elif p == "/vault/target":
            # 现在会往哪个目录写（界面用它去读审核清单：源目录 ≠ 导出目录）
            self._send(*_dom(dom_vault_tools.handle_vault_target(self)))
        elif p == "/vault/review":
            # 候选审核台账（只读）：待审 / 已通过 / 已驳回 + 批次。
            self._send(*_dom(dom_vault_tools.handle_vault_review_get(self)))
        elif p == "/materials/undo":
            # 可撤回的素材操作清单（新的在前）
            self._send(*_dom(dom_materials.handle_materials_undo_get(self)))
        elif p == "/materials/reconcile":
            # 索引与实物对账（零 token，只读）：把“登记表会骗人”摆给作者看。
            self._send(*_dom(dom_materials.handle_materials_reconcile(self)))
        elif p == "/materials/scan":
            # 阶段 1 会读哪些 / 跳过哪些（零 token，只读）：不让用户猜“算不算卡片”。
            self._send(*_dom(dom_materials.handle_materials_scan(self)))
        elif p == "/materials/receipt":
            # 上一轮阶段 1 进料回执（P0，2026-12-27）：读入/跳过/零产出。
            self._send(*_dom(dom_materials.handle_materials_receipt(self)))
        elif p == "/materials/screen":
            # 上一次 AI 初筛报告（P1，2026-12-27）：只读候选，不是判定。
            self._send(*_dom(dom_materials.handle_materials_screen(self)))
        elif p.startswith("/materials/read/"):
            # 实现已迁至 nf_api_domains.materials（P2 拆分）；此处只做转发。
            self._send(*_dom(dom_materials.handle_materials_read(
                self, unquote(p[len("/materials/read/"):]))))
        elif p == "/pool/stats":
            # 旧段落池规模（零 token 只读）；没建索引时 exists=false 并说清怎么建。
            self._send(*_dom(dom_materials.handle_pool_stats(self)))
        elif p == "/pool/search":
            # 检索旧段落 —— 只在作者查的时候用，写作提示词不引用它（P1=A）。
            self._send(*_dom(dom_materials.handle_pool_search(self)))
        elif p == "/pool/facets":
            # 检索下拉用的人名/地名（取索引里真出现过的）。
            self._send(*_dom(dom_materials.handle_pool_facets(self)))
        elif p == "/scraps/list":
            # 实现已迁至 nf_api_domains.materials（P2 拆分）；此处只做转发。
            self._send(*_dom(dom_materials.handle_scraps_list(self)))
        elif p == "/scraps/read":
            # 实现已迁至 nf_api_domains.materials（P2 拆分）；此处只做转发。
            self._send(*_dom(dom_materials.handle_scraps_read(self)))
        elif p == "/setting/versions":
            # 设定版本列表（2026-11-02，视频③对标）：快照一直在写，但人看不见。
            from utils import setting_versions as sv
            try:
                items = sv.list_versions(root=ROOT)
                live = sv.live_path(ROOT)
                _live_data = sv._load_json(live) if live.exists() else None
                self._send(200, {
                    "ok": True, "items": items, "count": len(items),
                    "live": {"exists": _live_data is not None,
                             "counts": sv._counts(_live_data) if _live_data else {}},
                    "note": "每次覆盖设定集前自动备份（setting_vN.json）；恢复前还会再备份当前版本",
                })
            except Exception as e:                       # noqa: BLE001
                self._send(500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]})
        elif p == "/setting/diff":
            # 两版对照：`?v=3`（和当前比）或 `?v=3&to=4`
            from utils import setting_versions as sv
            qs = parse_qs(self.path.split("?", 1)[1] if "?" in self.path else "")
            try:
                v = int((qs.get("v") or ["0"])[0])
            except ValueError:
                v = 0
            if v < 1:
                self._send(400, {"ok": False, "error": "v 必填且为历史版本号"})
            else:
                to_raw = (qs.get("to") or [""])[0]
                try:
                    to_v = int(to_raw) if to_raw else None
                    self._send(200, {"ok": True, **sv.diff(v, to_v, root=ROOT)})
                except FileNotFoundError as e:
                    self._send(404, {"ok": False, "error": str(e)})
                except Exception as e:                   # noqa: BLE001
                    self._send(500, {"ok": False,
                                     "error": type(e).__name__ + ": " + str(e)[:200]})
        elif p == "/setting/current":
            # 实现已迁至 nf_api_domains.materials（P2 拆分）；此处只做转发。
            self._send(*_dom(dom_materials.handle_setting_current(self)))
        elif p == "/setting/appearances":
            # 实现已迁至 nf_api_domains.materials（P2 拆分）；此处只做转发。
            self._send(*_dom(dom_materials.handle_setting_appearances(self)))
        elif p == "/setting/graph_positions":
            # 关系图节点位置（2026-12-23）：按书名存项目数据，不再只靠 localStorage。
            self._send(*_dom(dom_setting_state.handle_graph_positions_get(self)))
        elif p == "/setting/relation_overrides":
            # 关系覆盖层读侧（2026-12-20）：没有文件 = 空覆盖（不是 404）。
            self._send(*_dom(dom_setting_state.handle_relation_overrides_get(self)))
        elif p == "/setting/conflicts":
            # 素材冲突清单（A3 读侧，零 token）→ 实现见 nf_api_domains.setting_state
            self._send(*_dom(dom_setting_state.handle_setting_conflicts(self)))
        elif p == "/setting/canon":
            # canon 快照元信息（默认不含全文，?full=1 才给）
            self._send(*_dom(dom_setting_state.handle_setting_canon(self)))
        elif p == "/setting/provenance":
            # 条目来源链路（F21）：哪一版进来 / 现在这个值从哪版起 / 哪个文件导入
            self._send(*_dom(dom_setting_state.handle_setting_provenance(self)))
        elif p == "/setting/decision_ledger":
            # 裁决账本（2026-11-14）：只追加的流水，只读 —— 作者裁过什么、为什么。
            self._send(*_dom(dom_setting_state.handle_decision_ledger(self)))
        elif p == "/setting/names":
            # 设定集条目名（界面补全用，零 token）
            self._send(*_dom(dom_setting_state.handle_setting_names(self)))
        elif p == "/setting/interaction":
            # 两人同场互动约束（C 组“关系网驱动互动”，零 token、只读设定原文）
            self._send(*_dom(dom_setting_state.handle_setting_interaction(self)))
        elif p == "/setting/stale":
            # 设定引用过期清单（M10）：条目记 sources（章号 + 版本），读时现算。
            # 零 token、不写文件；checked=false = 设定集缺失（“没查”≠“没问题”）。
            self._send(*_dom(dom_setting_state.handle_setting_stale(self)))
        elif p == "/setting/impact":
            # 设定改了之后哪些已检查的章要复检（P1-5，2026-11-19）：与 /setting/stale
            # 方向相反；checked=false = 还没有基线（“没算过”≠“全都对得上”）。
            self._send(*_dom(dom_setting_state.handle_setting_impact(self)))
        elif p == "/outline/graph":
            # 情节图数据（2026-11-02，视频②对标）：章=节点、顺序/共享角色=连线。
            # 零 token，纯解析 data/outline/chapters/*.md。
            from utils import plot_graph
            qs = parse_qs(self.path.split("?", 1)[1] if "?" in self.path else "")
            try:
                per_vol = int((qs.get("per_volume") or ["10"])[0])
            except ValueError:
                per_vol = 10
            try:
                lim = int((qs.get("limit") or ["0"])[0]) or None
            except ValueError:
                lim = None
            try:
                g = plot_graph.build_graph(root=ROOT, per_volume=per_vol, limit=lim)
                self._send(200, {"ok": True, **g})
            except Exception as e:                       # noqa: BLE001
                self._send(500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]})
        elif p == "/outline/chapters/list":
            # 实现已迁至 nf_api_domains.outline（P2 拆分）；此处只做转发。
            self._send(*_dom(dom_outline.handle_chapters_list(self)))
        elif p == "/outline/chapters/get":
            # 实现已迁至 nf_api_domains.outline（P2 拆分）；此处只做转发。
            self._send(*_dom(dom_outline.handle_chapters_get(self)))
        elif p == "/kb/search":
            # 知识库检索（供写作时注入上下文）
            # 2026-09-19 修复：原先直接引用 `get_vault_path()`，但该名字**从未导入**
            # → 该端点一旦被调用必抛 NameError（`pyflakes` 首次接入即报出）。
            try:
                from utils import kb_index
                if not _vault_ready(self):
                    return
                q = self._query()
                query = (q.get("q") or [""])[0]
                top = int((q.get("top") or ["5"])[0])
                chars = int((q.get("chars") or ["300"])[0])
                idx = kb_index.load_index()
                if not idx:
                    self._send(200, {"ok": False, "hint": "索引不存在，请先 POST /kb/build"})
                    return
                _vault = str(_kb_vault_path())
                results = kb_index.search(query, index=idx, top_k=top, vault_path=_vault)
                items = []
                for path, name, snippet, score in results:
                    items.append({"path": path, "name": name, "snippet": snippet[:chars], "score": score})
                self._send(200, {"ok": True, "query": query, "results": items})
            except Exception as e:
                self._send(500, {"error": type(e).__name__ + ": " + str(e)[:200]})
        elif p == "/kb/build":
            # 构建知识库索引（后台任务）
            try:
                from utils import kb_index
                if not _vault_ready(self):
                    return
                # 2026-11-07（B3 B 模型）：多个库同时建索引。
                from obsidian_bridge import get_vault_roots
                roots = [{"path": r["path"], "skip_dirs": r.get("skip_dirs")}
                         for r in get_vault_roots() if not r.get("missing")]
                idx = kb_index.build_index(roots, str(ROOT / "data" / "state" / "kb_index.pkl"))
                self._send(200, {"ok": True, "total_files": idx["total_files"],
                                 "terms": len(idx["terms"]),
                                 "vaults": idx.get("vaults") or [],
                                 "conflicts": len(idx.get("skipped_same_name") or [])})
            except Exception as e:
                self._send(500, {"error": type(e).__name__ + ": " + str(e)[:200]})
        elif p == "/proofread/report":
            # 实现已迁至 nf_api_domains.runtime（P2 拆分）；此处只做转发。
            self._send(*_dom(dom_runtime.handle_proofread_report(self)))
        elif p == "/estimate":
            # 实现已迁至 nf_api_domains.runtime（P2 拆分）；此处只做转发。
            self._send(*_dom(dom_runtime.handle_estimate(self)))
        elif p == "/book/pacing":
            # 实现已迁至 nf_api_domains.runtime（P2 拆分）；此处只做转发。
            self._send(*_dom(dom_runtime.handle_book_pacing(self)))
        elif p == "/homogeneity":
            # P1 同质化报告（零 token 只读）：?chapter=N 取单章，否则汇总。
            self._send(*_dom(dom_runtime.handle_homogeneity(self)))
        elif p == "/story_state":
            # P3 一致性账本（零 token 只读）：?chapter=N 只看那一章。
            self._send(*_dom(dom_runtime.handle_story_state(self)))
        elif p == "/consistency/report":
            # 一致性检查（2026-12-22，零 token 只读）：现算，不落报告文件。
            self._send(*_dom(dom_runtime.handle_consistency_report(self)))
        elif p == "/review/structure":
            # 结构指标（文学质量抽样提示，零 token 只读）：数据由 stage5 落盘。
            self._send(*_dom(dom_runtime.handle_review_structure(self)))
        elif p == "/review/ledger":
            # 七维评审账本（2026-10-20，零 token 只读）：?chapter=N 取单章明细。
            self._send(*_dom(dom_runtime.handle_review_ledger(self)))
        elif p == "/truncated":
            # 残稿清单（2026-10-20）：截断的正文一直隔离在盘上，但人看不见。
            self._send(*_dom(dom_runtime.handle_truncated(self)))
        elif p == "/gate/artifacts":
            # 审批门产物概况（2026-10-24，零 token 只读）：?stage=N。收件箱每个门
            # 要显示“这个阶段产出了什么”；stage 3/4/7 的产物是目录，前端
            # readPreview 只读单文件、数不出章节数/字数 —— 判据在 utils.stage_artifacts
            # 单源，这里只做转发。
            self._send(*_dom(dom_runtime.handle_gate_artifacts(self)))
        elif p == "/truncated/item":
            # 读一份残稿全文（?name=xxx.txt，只允许 basename）
            self._send(*_dom(dom_runtime.handle_truncated_read(self)))
        elif p == "/foreshadow":
            # 伏笔台账（2026-10-20，零 token 只读）：从章大纲“悬念钩子”抽取。
            self._send(*_dom(dom_runtime.handle_foreshadow(self)))
        elif p == "/foreshadow/ledger":
            # 伏笔账本（卡 2，2026-12-22）：手动账目 + 证据锚点 + 超期清单，只读。
            self._send(*_dom(dom_runtime.handle_foreshadow_ledger(self)))
        elif p == "/chapter_records":
            # 章后记录（卡 3，2026-12-22）：有记录的章汇总，或 ?chapter=N 取单章明细。
            self._send(*_dom(dom_chapter_records.handle_chapter_records(self)))
        elif p == "/chapter_records/entities":
            # 实体编号注册表（相关实体下拉/校验的唯一来源），只读。
            self._send(*_dom(dom_chapter_records.handle_chapter_records_entities(self)))
        elif p == "/volume_health":
            # 开卷前体检（卡 6，2026-12-22）：只读；不带 volume 时给可体检的卷清单。
            self._send(*_dom(dom_volume_health.handle_volume_health(self)))
        elif p == "/world_rule_cards":
            # 世界规则卡（卡 7，2026-12-22）：只读；确认前的草稿不进写作上下文。
            self._send(*_dom(dom_rule_cards.handle_world_rule_cards(self)))
        elif p == "/layered_cards":
            # 分层状态卡（卡 5，2026-12-23 接线）：只读；规划卡/分卷状态卡/章段映射。
            self._send(*_dom(dom_layered_cards.handle_layered_cards(self)))
        elif p == "/chapter_check/options":
            # 章后检查（卡 4，2026-12-23 接线）：当前章可勾选的世界规则 / 状态变化记录（只读）。
            self._send(*_dom(dom_chapter_check.handle_chapter_check_options(self)))
        elif p == "/decompose/consent":
            self._send(*_dom(dom_runtime.handle_decompose_consent(self)))
        elif p == "/decompose/snippets":
            self._send(*_dom(dom_runtime.handle_decompose_snippets(self)))
        elif p == "/chapters/versions":
            # 版本 + 哪一版是"被压缩前"（F19，2026-11-03）
            self._send(*_dom(dom_chapters.handle_chapters_versions(self)))
        elif p == "/chapters/history":
            # 实现已迁至 nf_api_domains.runtime（P2 拆分）；此处只做转发。
            self._send(*_dom(dom_runtime.handle_chapters_history(self)))
        elif p == "/chapters/write_log":
            # 这一章的改动流水（2026-11-15，P2-2）：只读、零 token。
            self._send(*_dom(dom_runtime.handle_write_log(self)))
        elif p == "/chapters/layers":
            # 三层正文现状（编辑器打开时先看这个）—— nf_api_domains.chapters
            self._send(*_dom(dom_chapters.handle_chapters_layers(self)))
        elif p == "/chapters/content":
            # 单章单层正文全文（编辑器读取）—— nf_api_domains.chapters
            self._send(*_dom(dom_chapters.handle_chapters_content(self)))
        elif p == "/chapters/candidates":
            # Best-of-N 候选（B2）：这章多写了几版、各多少分、哪版被选中 —— 只读
            self._send(*_dom(dom_chapters.handle_chapters_candidates(self)))
        elif p == "/chapters/annotations":
            # 段落批注 + 漂移判定（B5）：每次读都按当前正文重定位 —— 只读批注文件
            self._send(*_dom(dom_chapters.handle_chapters_annotations(self)))
        elif p == "/chapters/dispatch":
            # 派单候选（2026-11-25，总账 F7）：一次调用改多段的产出，逐条采用才写回
            self._send(*_dom(dom_chapters.handle_chapters_dispatch(self)))
        elif p == "/chapters/rerun/plan":
            # 单章重跑影响面预览（2026-11-04）：只读、零 token —— nf_api_domains.chapters
            self._send(*_dom(dom_chapters.handle_chapters_rerun_plan(self)))
        elif p == "/book_extract/list":
            # 提炼目录盘点（0.7.13）：章数/已摘要/运行态/花费 —— nf_api_domains.book_extract
            self._send(*_dom(dom_book_extract.handle_book_extract_list(self)))
        elif p == "/book_extract/status":
            # 单个提炼目录的进度（GUI 轮询；零 token）
            self._send(*_dom(dom_book_extract.handle_book_extract_status(self)))
        elif p == "/review/stage5/list":
            # 待裁定清单（只读，不含正文）
            self._send(*_dom(dom_stage5.handle_stage5_list(self)))
        elif p == "/review/products/pending":
            # 产物闸：已登记阶段的候选与状态（只读；批准动作在 POST 那边）
            self._send(*_dom(dom_products.handle_products_list(self)))
        elif p == "/review/products/content":
            # 产物闸：候选正文（只读，有上限 —— 批准前先看一眼）
            self._send(*_dom(dom_products.handle_products_content(self)))
        elif p == "/activity":
            # 执行方在做哪一步（只读；写入在 POST /activity/beat）
            self._send(*_dom(dom_activity.handle_activity_get(self)))
        elif p == "/review/stage5/chapter":
            # 单章裁定项（原文 + 模型改法，逐条）
            self._send(*_dom(dom_stage5.handle_stage5_chapter(self)))
        elif p == "/judge/benchmark":
            # 正例集清单（含免责声明文本；removed=1 时带已移除项）
            self._send(*_dom(dom_bench.handle_benchmark_list(self)))
        elif p == "/selftest/preflight":
            # 自检体检（零 token）：许可 / 引擎 / DSH 可执行 / 书与素材 / 前置阶段
            self._send(*_dom(dom_selftest.handle_selftest_preflight(self)))
        elif p == "/selftest/receipt":
            # 验收收据（零 token）：读 runs.db + 正文，回答“刚才那一跑成了没有”
            self._send(*_dom(dom_selftest.handle_selftest_receipt(self)))
        elif p == "/judge/report":
            # 判定总账（0.7.17，零 token）：读最近一次回测记录，不重跑、不写盘
            self._send(*_dom(dom_judge.handle_judge_report(self)))
        elif p == "/judge/chapter":
            # 单章缺陷单 + 原文 + 档位 + 三稿对照
            self._send(*_dom(dom_judge.handle_judge_chapter(self)))
        elif p == "/judge/inline_marks":
            # 阅读态行内标记（F2，2026-11-29）：按**当前层**跑规则，只回可定位命中。
            # 与 /judge/chapter 的区别是层的选择：那个固定 raw（回测口径），
            # 这个跟界面正在读的那一层走，否则段号会整体错位。
            self._send(*_dom(dom_judge.handle_judge_outline(self)))
        elif p == "/judge/events":
            # 作者勾选记录（读侧不设闸）
            self._send(*_dom(dom_judge.handle_judge_events_get(self)))
        elif p == "/judge/caliber":
            # 口径登记表 + 版本 + 消费方 + 产出方（M4）
            self._send(*_dom(dom_judge.handle_judge_caliber(self)))
        elif p == "/judge/feelings":
            # 第三条证据（M4）：模型候选 + 作者终裁状态（读侧不设闸）
            self._send(*_dom(dom_judge.handle_judge_feelings_get(self)))
        elif p == "/judge/destroy":
            # 三稿对照：哪一步把 6000 字削到 2000
            self._send(*_dom(dom_judge.handle_judge_destroy(self)))
        elif p == "/judge/artifact":
            # 成品与源稿一致性（R07）：字数 + 时间两项凭据，不做自动重出
            self._send(*_dom(dom_judge.handle_judge_artifact(self)))
        elif p == "/chapters/paragraphs":
            # 段落级读取（P0 精修轴）
            self._send(*_dom(dom_refine.handle_chapters_paragraphs(self)))
        elif p == "/chapters/paragraph/pending":
            # 改一段：读待采用的候选（改前/改后；模型候选或 self 草稿）
            self._send(*_dom(dom_refine.handle_paragraph_pending(self)))
        elif p == "/self/actions":
            # 按钮级派单：有哪些草稿、判据过没过（2026-11-08）
            self._send(*_dom(dom_refine.handle_self_actions_list(self)))
        elif p == "/chapters/paragraph/history":
            # 段落改写历史
            self._send(*_dom(dom_refine.handle_paragraph_history(self)))
        elif p == "/chapters/paragraph/diff":
            # 段落 diff 对比
            self._send(*_dom(dom_refine.handle_paragraph_diff(self)))
        elif p == "/style/drift":
            # 风格偏差检测（GET：基于历史记录对比）
            self._send(*_dom(dom_refine.handle_style_drift(self)))
        elif p == "/chapters/quality":
            # 实现已迁至 nf_api_domains.misc（P2 拆分）；此处只做转发。
            self._send(*_dom(dom_misc.handle_chapters_quality(self)))
        elif p == "/chapters/verify":
            # 实现已迁至 nf_api_domains.misc（P2 拆分）；此处只做转发。
            self._send(*_dom(dom_misc.handle_chapters_verify(self)))
        elif p == "/chapters/sections":
            # 节级字数（R1，2026-11-16）：这一章分几节、每节多少、哪一节空了。零 token。
            self._send(*_dom(dom_metrics.handle_chapters_sections(self)))
        elif p == "/chapters/metrics":
            # 分布型文风指标（R2）：连排对白 / 短对白比 / 段末短句比 / 说问密度。零 token。
            self._send(*_dom(dom_metrics.handle_chapters_metrics(self)))
        elif p == "/glossary":
            # 口径表（R4/R8）：术语→取值→首见章 + 历法写法。零 token。
            self._send(*_dom(dom_metrics.handle_glossary(self)))
        elif p == "/rounds":
            # 轮次表（R5）：一轮 = 一张判据表。
            self._send(*_dom(dom_metrics.handle_rounds(self)))
        elif p == "/logs/tail":
            # 实现已迁至 nf_api_domains.misc（P2 拆分）；此处只做转发。
            self._send(*_dom(dom_misc.handle_logs_tail(self)))
        elif p == "/about":
            # 实现已迁至 nf_api_domains.misc（P2 拆分）；此处只做转发。
            self._send(*_dom(dom_misc.handle_about(self)))
        elif p == "/agent/runs":
            # 实现已迁至 nf_api_domains.misc（P2 拆分）；此处只做转发。
            self._send(*_dom(dom_misc.handle_agent_runs(self)))
        elif p == "/remedy":
            # 实现已迁至 nf_api_domains.misc（P2 拆分）；此处只做转发。
            self._send(*_dom(dom_misc.handle_remedy(self)))
        elif p == "/context/book":
            # 整本视角（C4，2026-11-16）：设定/大纲/判定/伏笔/摘要/口径/轮次/成本，零 token。
            self._send(*_dom(dom_misc.handle_context_book(self)))
        elif p == "/chapters/context":
            # 上下文包（2026-11-05，零 token 只读）：这一章写作时会注入什么
            self._send(*_dom(dom_misc.handle_chapters_context(self)))
        elif p == "/costs/streaming":
            # 实现已迁至 nf_api_domains.misc（P2 拆分）；此处只做转发。
            self._send(*_dom(dom_misc.handle_costs_streaming(self)))
        elif p == "/costs/rates":
            # 定价表读取（GUI 定价编辑器）。
            self._send(*_dom(dom_misc.handle_costs_rates(self)))
        else:
            self._send(404, {"error": "未知路径 " + p + "（可用: /health /state /models "
                                      "/project/list /stage/{n}/run /stream/{job_id} /jobs/{id} "
                                      "/materials/* /scraps/* /setting/current /outline/chapters/* "
                                      "/kb/search /kb/build /auto_rewrite/run /review/* "
                                      "/proofread/report /estimate /book/pacing "
                                      "/gate/artifacts "
                                      "/chapters/history /chapters/quality /costs/streaming "
                                      "/logs/tail /stage/skip /about /project/create）"})

    # ---- POST ----
    def do_POST(self):
        p = norm_path(self)
        body = self._body()

        # ---- 许可协议总闸（2026-11-18，先于 Agent 守卫判）----
        # 顺序有讲究：未确认时连"这是什么操作"都不必讨论 —— 回一句前提没满足，
        # 比回一句 403 禁止更准确（后者会让人以为"换个来源就能过"）。
        # 签字端点是唯一例外，且它自己有 GUI 双因子校验（域模块里）。
        if p not in LICENSE_OPEN_POST and not license_state().get("acked"):
            self._send(403, license_block_payload())
            return
        if p == "/license/ack":
            self._send(*_dom(dom_license_gate.handle_license_ack(self, body)))
            return

        # Agent 模式安全守卫：禁止外部 Agent 调用敏感操作
        # 仅当 agent_mode=true 且请求路径在禁止列表中时生效
        # GUI 请求不受限制 —— 但“是不是 GUI”必须用**双因子**判：
        # 来源头 + 主进程签发 token，唯一实现在 agent_guard.is_trusted_gui。
        #
        # ⚠️ 旧实现只看 X-Mofang-Source != "gui"：该头任何本机进程都能伪造，
        # 伪造一个就跳过整张禁用名单（2026-10-06 红队复现，见 is_trusted_gui 上方）。
        #
        # 判据（禁止清单 / 模式判定 / 审计落盘）统一在 utils/agent_guard ——
        # CLI 侧（approve.py / reject.py）用**同一份**，否则两边必然漂移出后门。
        trusted_gui = agent_guard.is_trusted_gui(self.headers)
        if not trusted_gui:
            # 自称来源留痕：伪造 gui 头的请求必须在台账里看得出来
            src_claim = agent_guard.normalize_source(
                self.headers.get(agent_guard.GUI_SOURCE_HEADER, ""))
            audit_src = src_claim or "agent"
            if src_claim in agent_guard.HUMAN_SOURCES:
                audit_src = src_claim + "(untrusted)"
            cfg_check, _ = load_all()
            if agent_guard.agent_mode_enabled(cfg_check):
                if agent_guard.is_forbidden_in_agent_mode(p):
                    _log_audit(p, "POST", 403, source=audit_src, detail="blocked")
                    # V5 拒文泄题（2026-10-04）：拒文与 CLI 侧共用同一份零通道文案
                    # （旧文案等于向挨拒者传授来源头的伪造通道）。
                    self._send(403, {"ok": False,
                                     "error": agent_guard.refusal_message(
                                         p, "非 GUI 来源", entry="HTTP POST")})
                    return
                # 非禁止操作也记录审计日志
                _log_audit(p, "POST", 0, source=audit_src, detail="allowed")

                # ---- 花销闸（C5，2026-11-20 作者拍板）----
                # 会真调模型的端点 = 花作者的钱。外部 Agent 只能在作者签过
                # “花销授权”（GUI、限次数、限时）后跑；自己不能签（授权端点在禁单里）。
                # 为什么放在“禁单之后”：禁单是“这件事永远归作者”，花销闸是
                # “这件事可以做，但额度得作者给” —— 两类拒因要能分开说。
                _spend = agent_guard.money_gate(cfg_check, p, fake=ALLOW_FAKE, root=ROOT)
                if _spend.get("blocked"):
                    _log_audit(p, "POST", 403, source=audit_src,
                               detail="spend-blocked:" + str(_spend.get("reason") or ""))
                    self._send(403, {"ok": False,
                                     "spend_blocked": True,
                                     "reason": _spend.get("reason"),
                                     "engine": _spend.get("engine"),
                                     "grant": _spend.get("status"),
                                     "error": agent_guard.spend_refusal_message(p, _spend)})
                    return

        # ---- engine: self 的前置拒绝（2026-11-04，试跑第 19/21 条）----
        # 这些端点确定要调模型，self（只出任务书）下必然失败。失败时原先露出的是
        # “发起调用的阶段代码走错了分支”—— 给开发者看的，作者只会读成“这软件坏了”。
        # 在入口翻成人话 + 指出下一步，比让每个端点各写一遍可靠。
        if needs_model_endpoint(p):
            from utils.engine import needs_model_block_reason as _nmr
            _cfg_e, _ = load_all()
            _reason = _nmr(_cfg_e)
            if _reason:
                _log_audit(p, "POST", 400, source=("gui" if trusted_gui else audit_src),
                           detail="engine-self")
                self._send(400, {"ok": False, "error": _reason, "engine": "self",
                                 "hint": "切引擎：设置 → 运行引擎（direct / hermes）"})
                return

        # ---- 施工权裁决（2026-11-02，P5 · L-1）----
        # 不是"拦第二条流水线"，是**拦所有写入口**：段落重写、存稿、改设定、
        # 审批、打回、plan 落盘以前全是裸写，两个 agent 同时用必炸。
        # 单一真源 utils/lock_guard；/stop、/stream/*、/lock/* 永不拦 ——
        # 那是人来叫停和接管用的通道本身，拦了就把人锁在门外。
        _lock_block = lock_guard.check_write(
            str(_run_lock_path()), p, trusted_gui)
        if _lock_block:
            _log_audit(p, "POST", 409,
                       source=("gui" if trusted_gui else audit_src),
                       detail="write-locked")
            self._send(409, _lock_block)
            return

        try:
            if p.startswith("/stage/") and p.endswith("/run"):
                rest = p[len("/stage/"):-len("/run")]
                if not rest.isdigit() or int(rest) not in _VALID_STAGES:
                    self._send(400, {"error": "阶段号须为 %d-%d" % (_VALID_STAGES[0],
                                                                   _VALID_STAGES[-1])})
                    return
                cfg, _ = load_all()
                # self 下**不要**预构造客户端：它本来就不调模型，构造必抛
                # （2026-11-04 实测：self 引擎下点“运行阶段”直接 500，而正确行为是
                #   出任务书 —— 那条分支在 orchestrator 里）。
                from utils.engine import resolve_engine as _re_stage
                if _re_stage(cfg) != "self":
                    _client_for_env(cfg, "default")  # 测试模式预检（真实模式构造仅告警）
                only = int(rest)
                from_stage = int(body.get("from_stage") or only)
                if body.get("only_stage") is False:
                    only = None

                # 章范围（2026-11-02，清单第 1 条）：只对阶段 4 有意义。
                # 写错了一律 400 说清格式 —— 静默忽略 = 用户以为限了范围、实际整本跑完。
                _scope = None
                if only == 4 and body.get("chapters"):
                    from stage4_writing import parse_chapter_scope
                    try:
                        _scope = parse_chapter_scope(body.get("chapters"))
                    except ValueError as e:
                        self._send(400, {"ok": False,
                                         "error": "章范围写错了：%s" % e})
                        return

                # 是否启用流式输出
                want_stream = bool(body.get("stream"))

                if want_stream:
                    # 先创建 streamer 占位，再启动 job
                    job_id_preview = time.strftime("%Y%m%d_%H%M%S_") + "pending"
                    stream_q = queue.Queue(maxsize=10000)
                    stop_ev = threading.Event()
                    with STREAMERS_LOCK:
                        STREAMERS[job_id_preview] = {
                            "queue": stream_q,
                            "stop": stop_ev,
                            "text": [],
                        }

                    jid, err = start_job(
                        "stage" + rest,
                        act_run_stage_streamed(cfg, only, from_stage,
                                              job_id_preview, stream_q, stop_ev,
                                              chapters=_scope))
                    if err:
                        with STREAMERS_LOCK:
                            STREAMERS.pop(job_id_preview, None)
                        self._send(409, {"error": err})
                        return
                    # 将 preview 关联到真实 job
                    with STREAMERS_LOCK:
                        if jid not in STREAMERS and job_id_preview in STREAMERS:
                            STREAMERS[jid] = STREAMERS.pop(job_id_preview)
                    # job 真起来了才清暂停旗标：409 冲突时什么都没恢复，旗标不能动。
                    _cleared = clear_budget_pause()
                    self._send(202, {"job_id": jid, "stage": only,
                                     "from_stage": from_stage, "stream": True,
                                     "cleared_pause": _cleared})
                else:
                    jid, err = start_job("stage" + rest,
                                         act_run_stage(cfg, only, from_stage, chapters=_scope))
                    if err:
                        self._send(409, {"error": err})
                    else:
                        _cleared = clear_budget_pause()
                        self._send(202, {"job_id": jid, "stage": only,
                                         "from_stage": from_stage,
                                         "chapters": sorted(_scope) if _scope else None,
                                         "cleared_pause": _cleared})
            elif p == "/stages/run":
                # 自由模式（活一）：勾选多道工序一次跑。解析/互斥/报缺与 CLI
                # **同一份判据**（utils.stage_select），GUI 与命令行不会各判各的。
                raw = body.get("stages")
                if not isinstance(raw, (list, tuple)) or not raw:
                    self._send(400, {"error": "stages 必须是非空数组，如 [3, 5, 7]"})
                    return
                try:
                    stages = parse_stages(",".join(str(x) for x in raw))
                except (TypeError, ValueError) as e:
                    self._send(400, {"error": str(e)})
                    return
                # 执行前统一拦一次（orchestrator 内部还会再拦一道，防竞态）：
                # 409 让 GUI 当场把“缺什么 / 哪件产的 / 建议先跑哪件”显示出来，
                # 而不是先建 job 再让人去翻日志。
                prog = ProgressManager(ROOT / "data" / "state" / "progress.json")
                todo = [n for n in stages if prog.stage_status(n) != "done"]
                problems = preflight_lines(todo, str(ROOT), will_produce=todo)
                if problems:
                    self._send(409, {"error": "所选工序缺上游产物",
                                     "problems": problems, "stages": stages})
                    return
                cfg, _ = load_all()
                _client_for_env(cfg, "default")
                jid, err = start_job("stages", act_run_stages(cfg, stages))
                if err:
                    self._send(409, {"error": err})
                else:
                    self._send(202, {"job_id": jid, "stages": stages})
            elif p == "/import/docx":
                # Word 稿导入（活二）：预览与落盘同一个口，靠 body 区分。
                # 不给 yes 且 preview=false → 返回预检清单但**不落盘**（红线2），
                # GUI 拿到清单弹确认框再带 yes 重发。
                path = str(body.get("path") or "").strip()
                if not path:
                    self._send(400, {"error": "path 必填（要导入的 .docx 路径）"})
                    return
                tier = str(body.get("tier") or "raw")
                if tier not in ("raw", "checked", "refined"):
                    self._send(400, {"error": "tier 只能是 raw / checked / refined"})
                    return
                res = import_docx_mod.import_docx(
                    path, tier=tier, root=str(ROOT),
                    yes=bool(body.get("yes")),
                    single=bool(body.get("single")),
                    split_by=(str(body["split_by"]) if body.get("split_by") else None),
                    preview_only=bool(body.get("preview")),
                    overwrite=bool(body.get("overwrite")),
                    interactive=False)     # HTTP 没有 stdin：不给 yes 就只出清单
                payload = {k: v for k, v in res.items() if k != "chapters"}
                # 2026-12-29（卡 b6957860 P2-1）：导入 docx 时只读标点体检（不写盘）。
                # 只对确实存在的 .docx 跑；读不到/跑不起来就 unknown，不冒充通过。
                try:
                    _pdoc = Path(path)
                    if _pdoc.suffix.lower() == ".docx" and _pdoc.is_file():
                        from utils.docx_punct import gui_check as _punct_gui_check
                        payload["punct_check"] = _punct_gui_check(str(_pdoc))
                except Exception as _pe:                      # noqa: BLE001
                    payload["punct_check"] = {
                        "state": "unknown",
                        "text": "标点体检没跑起来（不代表没问题）：%s: %s"
                                % (type(_pe).__name__, str(_pe)[:120]),
                    }
                self._send(200 if res.get("ok") else 400, payload)
            elif p == "/costs/rates":
                # 定价表保存（GUI 定价编辑器写入）。
                self._send(*_dom(dom_misc.handle_costs_rates_save(self, body)))
            elif p == "/costs/rates/import":
                # 定价批量导入：confirm=false 预览 / true 落盘（GUI 粘贴框）。
                self._send(*_dom(dom_misc.handle_costs_rates_import(self, body)))
            elif p == "/intervene":
                self._send(*_dom(dom_run_control.handle_intervene(self, body)))
            elif p == "/pipeline/finish_chapter":
                self._send(*_dom(dom_run_control.handle_finish_chapter(self, body)))
            elif p == "/lock/takeover":
                self._send(*_dom(dom_run_control.handle_lock_takeover(self, body)))
            elif p == "/lock/release":
                self._send(*_dom(dom_run_control.handle_lock_release(self, body)))
            elif p == "/stop":
                self._send(*_dom(dom_run_control.handle_stop(self, body)))
            elif p == "/stream/pause":
                self._send(*_dom(dom_run_control.handle_stream_pause(self, body)))
            elif p == "/stream/resume":
                self._send(*_dom(dom_run_control.handle_stream_resume(self, body)))
            elif p == "/approve":
                stage = int(body.get("stage") or 0)
                # 阶段 8（Markdown 导出）同样是可审批的阶段：它出现在 /state，
                # GUI 会给它“确认”按钮 —— 校验若只收到 7 就是自相矛盾的死路。
                if stage not in _VALID_STAGES:
                    self._send(400, {"error": "stage 须为 %d-%d" % (_VALID_STAGES[0],
                                                                    _VALID_STAGES[-1])})
                    return
                ok, msg = act_approve(stage, bool(body.get("revoke")))
                self._send(200 if ok else 409, {"ok": ok, "message": msg})
            elif p == "/reject":
                stage = int(body.get("stage") or 0)
                if stage not in reject_mod.DOWNSTREAM_ARTIFACTS:
                    _lo, _hi = min(reject_mod.DOWNSTREAM_ARTIFACTS), max(reject_mod.DOWNSTREAM_ARTIFACTS)
                    self._send(400, {"error": "stage 须为 %d-%d" % (_lo, _hi)})
                    return
                ok, msg = act_reject(stage, str(body.get("reason") or ""),
                                     dry_run=bool(body.get("dry_run")))
                self._send(200 if ok else 400, {"ok": ok, "message": msg})
            elif p == "/stage/skip":
                # 人工跳过阶段（GUI 错误恢复一级入口用）。必须显式 confirm:true，
                # 避免误点把整条管线放行。
                stage = int(body.get("stage") or 0)
                if stage not in _VALID_STAGES:
                    self._send(400, {"error": "stage 须为 %d-%d" % (_VALID_STAGES[0],
                                                                    _VALID_STAGES[-1])})
                    return
                if not body.get("confirm"):
                    self._send(400, {"error": "缺少 confirm:true（跳过阶段会标记为已完成，需显式确认）"})
                    return
                ok, msg = act_skip_stage(stage, str(body.get("reason") or ""))
                self._send(200 if ok else 400, {"ok": ok, "message": msg,
                                                "missing": missing_artifacts(stage)})
            elif p == "/refine/outline":
                # 实现已迁至 nf_api_domains.refine（P2 拆分）；此处只做转发。
                self._send(*_dom(dom_refine.handle_refine_outline(self, body)))
            elif p == "/outline/segments/set":
                # 丙4 分段审批标记（写侧）：GUI 双因子闸在域模块内，此处只转发。
                self._send(*_dom(dom_segments.handle_segments_set(self, body)))
            elif p == "/outline/compass":
                # 指南针写侧：校验不过拒绝写入（长线>5/方向过短/规模非整数）；
                # 终局方向变更自动留 history。创作决策非安全闸门，Agent 可代设。
                self._send(*_dom(dom_outline.handle_compass_save(self, body)))
            # ---- 大纲结构化面板（任务1/2/3/4）----
            elif p == "/outline/save":
                _dest, _is_cand = _outline_write_target(self, 2, OUTLINE_REL)
                ok, res = act_outline_save(body.get("content"),
                                           target=str(_dest) if _is_cand else None,
                                           expected_mtime=body.get("expected_mtime"))
                if ok:
                    res["ok"] = True
                    if not _is_cand:
                        _note_author_edit(self, 2, OUTLINE_REL)
                    self._send(200, res)
                elif isinstance(res, dict) and res.get("conflict"):
                    # 409 而不是 400：客户端要能区分"你提交的东西不对"与
                    # "你手上的副本过期了"，后者该去刷新而不是改内容。
                    self._send(409, dict(res, ok=False))
                else:
                    self._send(400, {"ok": False, "error": res})
            elif p == "/outline/restore":
                ok, res = act_outline_restore(body.get("version"))
                if ok:
                    res["ok"] = True
                    _note_author_edit(self, 2, OUTLINE_REL)
                    self._send(200, res)
                else:
                    self._send(400, {"ok": False, "error": res})
            elif p == "/outline/chapters/save":
                # 结构化编辑器保存单章大纲（验证+备份+写盘）。
                # 注意：这一行 elif 曾经丢失，导致本段代码变成 /outline/restore 分支的
                # 裸尾随代码 —— GUI 的“保存本章大纲”404，而 restore 会二次发送响应
                # 触发 headers already sent。新增分支务必确认 elif 守卫存在。
                try:
                    n = int(body.get("n") or 0)
                    content = body.get("content") or ""
                    if not (1 <= n <= 999):
                        self._send(400, {"error": "n 须为 1-999"})
                        return
                    if not content.strip():
                        self._send(400, {"error": "内容为空"})
                        return
                    if "核心事件" not in content:
                        self._send(400, {"error": "缺少“核心事件”字段"})
                        return
                    if "涉及角色" not in content:
                        self._send(400, {"error": "缺少“涉及角色”字段"})
                        return
                    # 注：shutil / datetime 均已在模块顶层导入（勿在 do_POST 内再写裸 import，
                    # 否则该名会成为整个函数的局部名，遮蔽模块级同名对象 —— 本项目踩过此坑）
                    # 落点按来源分叉（2026-11-12）：可信 GUI → 正式路径（并留作者批准记录）；
                    # 其他来源 → 产物闸候选区，正式稿一个字节不动。
                    _dest, _is_cand = _outline_write_target(
                        self, 3, CHAPTER_OUTLINE_REL % n)
                    path = _dest
                    path.parent.mkdir(parents=True, exist_ok=True)
                    # 指纹闸（2026-11-20）：与整份大纲同一套口径。必须在**备份之前** ——
                    # 反了就会在 `NN_v*.bak` 里堆出一串"没发生过的保存"，把真正的历史挤掉。
                    _exp = body.get("expected_mtime")
                    if _exp is not None:
                        _disk = path.stat().st_mtime if path.exists() else None
                        try:
                            _same = (_disk is not None
                                     and abs(float(_disk) - float(_exp)) <= 0.001)
                        except (TypeError, ValueError):
                            self._send(400, {"ok": False,
                                             "error": "expected_mtime 必须是数字"})
                            return
                        if not _same:
                            self._send(409, {
                                "ok": False,
                                "error": "盘上这份分章大纲已被改过（外部 Agent / "
                                         "另一个窗口 / CLI），本次未写入",
                                "mtime": _disk,
                                "hint": "点“刷新”看盘上版本，再决定要不要保存",
                            })
                            return
                    if not _is_cand and path.exists():
                        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
                        bak = path.parent / f"{n:02d}_v{ts}.bak"
                        shutil.copy2(path, bak)
                    path.write_text(content, encoding="utf-8")
                    if _is_cand:
                        self._send(200, {"ok": True, "n": n, "file": path.name,
                                         "candidate": str(path),
                                         "message": "已写入候选区 —— 你在界面上批准后"
                                                    "才会换进分章大纲"})
                    else:
                        _note_author_edit(self, 3, CHAPTER_OUTLINE_REL % n)
                        self._send(200, {"ok": True, "n": n, "file": path.name})
                except Exception as e:
                    self._send(500, {"error": type(e).__name__ + ": " + str(e)[:200]})
            elif p == "/outline/variants/generate":
                # 开局方案（动笔前定走向）：三张卡，每张带"代价"。
                # 走 start_job（LLM 调用 30s+），前端轮询 /jobs/{id}。
                try:
                    cfg, _ = load_all()
                    _client_for_env(cfg, "outliner")
                    jid, err = start_job(
                        "open_variants",
                        lambda: act_open_variants(str(body.get("note") or "")))
                    self._send(202 if not err else 409,
                               {"error": err} if err else {"job_id": jid})
                except Exception as e:
                    self._send(500, {"error": type(e).__name__ + ": " + str(e)[:200]})
            elif p == "/outline/variants/pick":
                vid = body.get("id")
                if vid in (None, ""):
                    self._send(400, {"error": "id 必填（选哪个方案）", "ok": False})
                    return
                ok, payload = act_open_variants_pick(vid)
                self._send(200 if ok else 400,
                           payload if ok else {"error": payload, "ok": False})
            elif p == "/outline/variants/clear":
                ok, payload = act_open_variants_clear()
                self._send(200, payload)
            elif p == "/decompose/snippets/candidates":
                # 只读、不落盘：候选只在响应里，勾选后才保存
                self._send(*_dom(dom_runtime.handle_decompose_candidates(self, body)))
            elif p == "/decompose/profile":
                ok, payload = act_decompose_profile(str(body.get("path") or "").strip())
                self._send(200 if ok else 400,
                           payload if ok else {"ok": False, "error": payload})
            elif p == "/decompose/snippets/save":
                ok, payload = act_save_snippets(body.get("picks"), body.get("source"))
                self._send(200 if ok else 400,
                           payload if ok else {"ok": False, "error": payload})
            elif p == "/decompose/snippets/clear":
                ok, payload = act_clear_snippets()
                self._send(200, payload)
            elif p == "/decompose/consent":
                ok, payload = act_set_consent(bool(body.get("agreed")))
                self._send(200, payload)
            elif p == "/refine/outline/node":
                # 实现已迁至 nf_api_domains.refine（P2 拆分）；此处只做转发。
                self._send(*_dom(dom_refine.handle_refine_outline_node(self, body)))
            elif p == "/chapters/paragraph/preview":
                # 改一段：只算不落（候选进 para_pending.json，正文不动）
                self._send(*_dom(dom_refine.handle_paragraph_preview(self, body)))
            elif p == "/chapters/metrics/annotate":
                # 指标命中项 → 段落批注（R3 前半）：批注带段号与原句，改不改由作者点。
                self._send(*_dom(dom_metrics.handle_chapters_metrics_annotate(self, body)))
            elif p == "/glossary":
                # 口径表写入 = 作者拍板的落点（改一个数只改这里一处）
                self._send(*_dom(dom_metrics.handle_glossary_set(self, body)))
            elif p == "/glossary/check":
                # 口径冲突检查（给 n 查一章；不给查全书并出跨章汇总）
                self._send(*_dom(dom_metrics.handle_glossary_check(self, body)))
            elif p == "/rounds":
                # 改判据表 / 切当前轮
                self._send(*_dom(dom_metrics.handle_rounds_set(self, body)))
            elif p == "/rounds/evaluate":
                # 这一轮达标了吗、差在哪几节
                self._send(*_dom(dom_metrics.handle_rounds_evaluate(self, body)))
            elif p == "/chapters/paragraph/apply":
                self._send(*_dom(dom_refine.handle_paragraph_apply(self, body)))
            elif p == "/chapters/paragraph/drop":
                self._send(*_dom(dom_refine.handle_paragraph_drop(self, body)))
            elif p == "/self/action/rewrite_chapter":
                # self 下整章重写出任务书（不调模型，草稿由外部写）
                self._send(*_dom(dom_refine.handle_self_rewrite_chapter(self, body)))
            elif p == "/self/action/apply":
                # 采用草稿 = 替换正式稿（先备份；必须 confirm: true）
                self._send(*_dom(dom_refine.handle_self_action_apply(self, body)))
            elif p == "/self/action/drop":
                self._send(*_dom(dom_refine.handle_self_action_drop(self, body)))
            elif p == "/refine/outline/undo":
                # 实现已迁至 nf_api_domains.refine（P2 拆分）；此处只做转发。
                self._send(*_dom(dom_refine.handle_refine_outline_undo(self)))
            elif p == "/stage/2/run-multi":
                count = int(body.get("count") or 3)
                if not (2 <= count <= 5):
                    self._send(400, {"error": "count 须为 2-5"})
                    return
                cfg, _ = load_all()
                _client_for_env(cfg, "default")
                interval = float(body.get("interval") or 2.0)
                jid, err = start_job("stage2_multi",
                                     act_stage2_run_multi(count, interval))
                self._send(202 if not err else 409, {"error": err} if err else {"job_id": jid, "count": count})
            elif p == "/outline/compose":
                sels = body.get("selections")
                if not isinstance(sels, list):
                    self._send(400, {"error": "selections 须为数组"})
                    return
                try:
                    act_src = int(body.get("act_source") or 1)
                except (TypeError, ValueError):
                    act_src = 1
                ok, res = act_outline_compose(sels, act_src,
                                              cleanup=bool(body.get("cleanup", True)))
                if ok:
                    res["ok"] = True
                    self._send(200, res)
                else:
                    self._send(400, {"ok": False, "error": res})
            elif p == "/outline/drafts/cleanup":
                ok, res = act_outline_drafts_cleanup()
                res["ok"] = True
                self._send(200, res)
            elif p == "/sandbox/review":
                # 沙盒审核动作（通过/驳回/退回）。实现已迁至 nf_api_domains.sandbox。
                # 语义红线：只改 data/state/sandbox_manifest.json 的状态，
                # 不写不删沙盒文件、绝不碰 vault —— 决策权始终在用户手里。
                # 必须把已读的 body 传进去：请求体是一次性流，handler 再读会挂死。
                self._send(*_dom(dom_sandbox.handle_sandbox_review(self, body)))
            elif p == "/writeback/create":
                # 成品回写起批：读成品 Word + 模板目录 → 模型出候选清单（不写草稿）。
                self._send(*_dom(dom_writeback.handle_writeback_create(self, body)))
            elif p == "/writeback/list/save":
                # 改清单条目/档位/模板列（人的动作；GUI 双因子）。
                self._send(*_dom(dom_writeback.handle_writeback_save_list(self, body)))
            elif p == "/writeback/release":
                # 清单放行：按所选模板生成草稿（人的动作；GUI 双因子）。
                self._send(*_dom(dom_writeback.handle_writeback_release(self, body)))
            elif p == "/writeback/draft/save":
                # 手改草稿（结构回检过才写；sha256 变自动回待审）。
                self._send(*_dom(dom_writeback.handle_writeback_save_draft(self, body)))
            elif p == "/writeback/review":
                # 审稿通过/驳回/退回待审（人的动作；通过才落库内沙盒）。
                self._send(*_dom(dom_writeback.handle_writeback_review(self, body)))
            elif p == "/writeback/revision/add":
                # 新增修订建议（文件/改前/改后/理由/出处；同队列）。
                self._send(*_dom(dom_writeback.handle_writeback_revision_add(self, body)))
            elif p == "/discuss/open":
                # 开讨论：写 data/discuss/NN/<主题>.md（只追加，不碰正文）
                self._send(*_dom(dom_thread.handle_discuss_open(self, body)))
            elif p == "/lookup/rebuild":
                self._send(*_dom(dom_lookup.handle_lookup_rebuild(self, body)))
            elif p == "/notes/add":
                self._send(*_dom(dom_lookup.handle_note_add(self, body)))
            elif p == "/rewrite/studio":
                # 改写工作室（感官扩写 / 去 AI 腔 / 读者视角）：只开讨论 + 出任务书，零 token
                self._send(*_dom(dom_studio.handle_rewrite_studio(self, body)))
            elif p == "/review/semantic":
                self._send(*_dom(dom_semrev.handle_review_semantic(self, body)))
            elif p == "/discuss/entry/open":
                # 条目级讨论：开题（只写 data/state/entry_discuss.json，不碰设定集）
                self._send(*_dom(dom_discuss.handle_entry_discuss_open(self, body)))
            elif p == "/discuss/entry/say":
                # 条目级讨论：追加一轮（AI 与作者都写同一份稿）
                self._send(*_dom(dom_discuss.handle_entry_discuss_say(self, body)))
            elif p == "/discuss/entry/decide":
                # 条目级讨论：作者定稿（与审批同族，Agent 不可代拍）
                self._send(*_dom(dom_discuss.handle_entry_discuss_decide(self, body)))
            elif p == "/discuss/say":
                # 追加一轮发言（AI 与作者都写同一份稿）
                self._send(*_dom(dom_thread.handle_discuss_say(self, body)))
            elif p == "/discuss/ai_turn":
                # AI 说一轮（2026-11-16）：异步 + 流式 + /stop 可中断。
                # 花钱的路径必须进 start_job —— 与流水线共用一把锁。
                self._send(*_dom(dom_thread.handle_discuss_ai_turn(self, body)))
            elif p == "/agent/cancel":
                # 取消一趟外派（C7，2026-11-16）：本进程持有的子会话会被真的杀掉；
                # 没有进程可杀时只标 cancelled，并在返回里说清"进程可能还在跑"。
                self._send(*_dom(dom_misc.handle_agent_cancel(self, body)))
            elif p == "/discuss/actions/apply":
                # 按 AI 的建议**生成候选**（C5，2026-11-16）：不直接改正文。
                # 段落级 → 候选区（作者再点采用）；整章重写 → 必须 confirm。
                self._send(*_dom(dom_thread.handle_discuss_action_apply(self, body)))
            elif p == "/discuss/actions/annotate":
                # 按 AI 的建议**落成批注**（2026-11-17）：不调模型、不改正文；
                # 定位失败就拒（绝不猜段号）。之后在批注列表点“改这一处”。
                self._send(*_dom(dom_thread.handle_discuss_action_annotate(self, body)))
            elif p == "/discuss/actions/dismiss":
                # 放弃一条建议：讨论稿与正文都不动
                self._send(*_dom(dom_thread.handle_discuss_action_dismiss(self, body)))
            elif p == "/discuss/compress":
                # 老轮次压成摘要（C11）：只动 session.json，讨论稿一个字节不改
                self._send(*_dom(dom_thread.handle_discuss_compress(self, body)))
            elif p == "/discuss/decide":
                # 作者拍板 → 约束进写作提示词（与审批同族，Agent 不可代拍）
                self._send(*_dom(dom_thread.handle_discuss_decide(self, body)))
            elif p == "/critique/issue":
                # 作者记一条批评问题（GUI-only，外部 Agent 403）
                self._send(*_dom(dom_critique.handle_critique_issue(self, body)))
            elif p == "/critique/position":
                # 提候选写法（Agent 可调，服务端按来源写 by）
                self._send(*_dom(dom_critique.handle_critique_position(self, body)))
            elif p == "/critique/argument":
                # 写支持/反对（Agent 可调，服务端按来源写 by）
                self._send(*_dom(dom_critique.handle_critique_argument(self, body)))
            elif p == "/critique/decide":
                # 作者定现行/否掉（GUI-only，外部 Agent 403）
                self._send(*_dom(dom_critique.handle_critique_decide(self, body)))
            elif p == "/critique/supersede":
                # 作者让新写法取代旧的（GUI-only，双向链接）
                self._send(*_dom(dom_critique.handle_critique_supersede(self, body)))
            elif p == "/critique/requote":
                # 作者给写法换原文锚点（GUI-only）
                self._send(*_dom(dom_critique.handle_critique_requote(self, body)))
            elif p == "/outline/discussion/apply":
                # 讨论提案（P0-1 落地协议）：agent 可调用 —— 只写提案文件到
                # data/outline/drafts/ 并登记 pending，不碰章大纲。批准那一步
                # （真正写回）走 /outline/discussion/review，在禁用名单里。
                self._send(*_dom(dom_discuss.handle_discussion_apply(self, body)))
            elif p == "/outline/discussion/review":
                # 提案审批：approve 会把优化点写回章大纲（写前备份）——审批族，
                # 已列入 FORBIDDEN_IN_AGENT_MODE，agent 不可自批。
                self._send(*_dom(dom_discuss.handle_discussion_review(self, body)))
            elif p == "/setting/restore":
                # 恢复到历史版本（2026-11-02，视频③）：破坏性，只归人。
                if not trusted_gui:
                    self._send(403, {"ok": False,
                                     "error": "恢复设定集只能由界面发起（它会整体替换当前设定）"})
                    return
                try:
                    v = int(body.get("v") or 0)
                except (TypeError, ValueError):
                    v = 0
                if v < 1:
                    self._send(400, {"ok": False, "error": "v 必填且为历史版本号"})
                    return
                from utils import setting_versions as sv
                ok, msg = sv.restore(v, root=ROOT)
                self._send(200 if ok else 400, {"ok": ok, "message": msg})
            elif p == "/setting/conflict/resolve":
                # 人工分歧的裁决（2026-11-14）：GUI-only —— 摆事实谁都能写，签字只有作者。
                # 只记账（decision_ledger.json），不改设定集；账本只追加。
                self._send(*_dom(dom_setting_state.handle_conflict_resolve(self, body)))
            elif p == "/setting/status":
                # 人工拍板（A3 写侧）：把条目标为 adopted/rejected/uncertain。
                # reject 会**先写墓碑**（不依赖设定集条目）；人工结果带
                # status_source="human"，下一轮 stage1 的 apply_status 会跳过它。
                # 同沙盒审核：必须传已读的 body（请求体是一次性流）。
                self._send(*_dom(dom_setting_state.handle_setting_status(self, body)))
            elif p == "/setting/stale/link":
                # 把现有“条目 × 章节”引用补登记进 sources（只增不改，机械动作）。
                # 已登记的那条哪怕章改过也不刷新 —— 待核只能由作者逐条确认。
                self._send(*_dom(dom_setting_state.handle_setting_stale_link(self, body)))
            elif p == "/setting/stale/review":
                # 作者核对（confirm / drop）：GUI-only 双因子 + 禁用名单第二道闸。
                # 实现内部已做 _gui_only，这里只是路由。
                self._send(*_dom(dom_setting_state.handle_setting_stale_review(self, body)))
            elif p == "/config/project":
                try:
                    self._send(200, {"ok": True, "config": pc_get_config()})
                except Exception as e:
                    self._send(500, {"error": type(e).__name__ + ": " + str(e)[:200]})
            elif p == "/setting/save":
                # 实现搬进 nf_api_domains.setting_state（问题总账第 3 条：分发器留 elif，
                # 分支体搬走）。指纹闸 / 备份 / 写盘顺序见该函数文档。
                self._send(*_dom(dom_setting_state.handle_setting_save(self, body)))
            elif p == "/setting/graph_positions":
                # 只写布局偏好；独立文件 + 写前备份，不动 setting.json。
                self._send(*_dom(dom_setting_state.handle_graph_positions_post(self, body)))
            elif p == "/setting/relation_overrides":
                # 关系覆盖层写侧（2026-12-20）：只写 relationOverrides.json，不改 setting.json；
                # expected_mtime 对不上 → 409，成功写前留 history 备份。
                self._send(*_dom(dom_setting_state.handle_relation_overrides_post(self, body)))
            elif p == "/setting/character":
                # 关系图上加/改名/删人物（2026-12-21，P3）：写回 setting.json + 同步引用；
                # 指纹/备份/校验在 handle_character_post。
                self._send(*_dom(dom_setting_state.handle_character_post(self, body)))
            elif p == "/setting/vault_merge":
                # 从已绑定的设定库增量合并（2026-12-06）：语义在
                # obsidian_integrate.merge_setting_from_vault，这里只转发。
                self._send(*_dom(dom_project.handle_setting_vault_merge(self, body)))
            elif p == "/refine/chapter":
                self._send(*_dom(dom_refine.handle_refine_chapter(self, body)))
            elif p == "/refine/paragraph":
                self._send(*_dom(dom_refine.handle_refine_paragraph(self, body)))
            elif p == "/outline/field/candidates":
                # 定向改写候选生成（C 兜底）：单轮 2-3 候选，不碰章大纲
                self._send(*_dom(dom_refine.handle_field_candidates(self, body)))
            elif p == "/outline/field/current":
                # 读某章某字段当前值（GUI 打开改写面板时预填）
                self._send(*_dom(dom_refine.handle_field_current(self, body)))
            elif p == "/outline/field/submit":
                # 选定候选 → 落提案进待审队列（写回归用户在“审核”页签批准）
                self._send(*_dom(dom_refine.handle_field_submit(self, body)))
            elif p == "/outline/sample/candidates":
                # 分支样例生成（选项可视化）：同章 2-3 个方向，不碰章大纲
                self._send(*_dom(dom_refine.handle_branch_candidates(self, body)))
            elif p == "/outline/sample/current":
                # 读某章已选定的写作方向（面板顶部显示“已选”）
                self._send(*_dom(dom_refine.handle_branch_current(self, body)))
            elif p == "/outline/sample/submit":
                # 选定方向 → 落样例类提案（写回归用户在“审核”页签批准）
                self._send(*_dom(dom_refine.handle_branch_submit(self, body)))
            elif p == "/chapters/paragraph/restore":
                self._send(*_dom(dom_refine.handle_paragraph_restore(self, body)))
            elif p == "/chapters/paragraph/save":
                # 手改一段并保存（2026-11-02，清单第 8 条）
                self._send(*_dom(dom_refine.handle_paragraph_save(self, body)))
            elif p == "/style/drift":
                self._send(*_dom(dom_refine.handle_style_drift_post(self, body)))
            elif p == "/chapters/save":
                # 用户手改正文落盘（零 token）。护栏：备份旧稿 / 补标题 /
                # 标点归一化 / expected_mtime 并发保护 —— 见 nf_api_domains.chapters
                self._send(*_dom(dom_chapters.handle_chapters_save(self, body)))
            elif p == "/chapters/rewrite":
                # 重写整章（走阶段 4，花 token）：旧稿先备份，只跑这一章
                self._send(*_dom(dom_chapters.handle_chapters_rewrite(self, body)))
            elif p == "/chapters/candidates/apply":
                # 采用某个候选（B2）：与手改正文同族 —— 零 token 覆盖正文，故 GUI-only
                self._send(*_dom(dom_chapters.handle_chapters_candidates_apply(self, body)))
            elif p == "/chapters/annotations":
                # 段落批注（B5）：挂注 / 标已处理 / 删除 —— 笔记类，不动正文
                self._send(*_dom(dom_chapters.handle_chapters_annotations_set(self, body)))
            elif p == "/chapters/dispatch":
                # 派单候选：save 写候选（不动正文）/ apply 采用（GUI-only，零 token 覆盖正文）
                self._send(*_dom(dom_chapters.handle_chapters_dispatch_set(self, body)))
            elif p == "/chapters/rerun":
                # 单章纵向重跑（4→5→6，花 token）：只作废/重算这一章，
                # 其他章三层稿与进度一律不动（2026-11-04，task-20261104-002）
                self._send(*_dom(dom_chapters.handle_chapters_rerun(self, body)))
            elif p == "/book_extract/preview":
                # 成书提炼预演：只数标题/字数/预计调用数，**不写盘、不调模型**
                self._send(*_dom(dom_book_extract.handle_book_extract_preview(self, body)))
            elif p == "/book_extract/init":
                # 拆章建目录（同名已存在 → 409，不覆盖）
                self._send(*_dom(dom_book_extract.handle_book_extract_init(self, body)))
            elif p == "/book_extract/run":
                # 后台跑成书提炼管线（花 token；与流水线共用一把锁）
                self._send(*_dom(dom_book_extract.handle_book_extract_run(self, body)))
            elif p == "/book_extract/merge":
                # 并进 setting.json：默认只预演，yes=true 才写（写前备份）
                self._send(*_dom(dom_book_extract.handle_book_extract_merge(self, body)))
            elif p == "/review/stage5/decide":
                # 作者逐条勾“采用/不采用”（GUI-only，见 agent_guard）
                self._send(*_dom(dom_stage5.handle_stage5_decide(self, body)))
            elif p == "/review/stage5/apply":
                # 合成 checked/NN.md（GUI-only）
                self._send(*_dom(dom_stage5.handle_stage5_apply(self, body)))
            elif p == "/review/products/decide":
                # 产物闸：作者批准/驳回某一版候选（GUI-only，见 agent_guard）
                self._send(*_dom(dom_products.handle_products_decide(self, body)))
            elif p == "/review/chapter_function/report":
                # 章职能核查落盘（零 token）：写 data/review/chapter_function.{json,md}
                self._send(*_dom(dom_runtime.handle_chapter_function_report(self, body)))
            elif p == "/activity/beat":
                # 执行方报一步（agent 也可调：这是记录，不是审批）
                self._send(*_dom(dom_activity.handle_activity_beat(self, body)))
            elif p == "/judge/benchmark/import":
                # 导入正例（GUI-only，必须带免责声明确认）
                self._send(*_dom(dom_bench.handle_benchmark_import(self, body)))
            elif p == "/judge/benchmark/remove":
                # 移出基准集（可恢复；GUI-only）
                self._send(*_dom(dom_bench.handle_benchmark_remove(self, body)))
            elif p == "/judge/benchmark/restore":
                # 恢复已移除的正例（GUI-only）
                self._send(*_dom(dom_bench.handle_benchmark_restore(self, body)))
            elif p == "/judge/run":
                # 全量回测（零 token）：只读 raw，跑完只写 records.json
                self._send(*_dom(dom_judge.handle_judge_run(self, body)))
            elif p == "/selftest/chapter":
                # 试跑一章（**会消耗一次模型调用**，GUI-only）：唯一花钱的自检入口
                self._send(*_dom(dom_selftest.handle_selftest_chapter(self, body)))
            elif p == "/judge/events":
                # 作者勾“这章发生了几件事”（F03b 唯一硬门；GUI-only 由 agent_guard 拦）
                self._send(*_dom(dom_judge.handle_judge_events_set(self, body)))
            elif p == "/judge/sentence":
                # 逐句裁定（F12）：二值 + 理由必填
                self._send(*_dom(dom_judge.handle_judge_sentence(self, body)))
            elif p == "/judge/book_reject":
                # B2 整本否掉（业务界定 A3/S07）：理由必填，只落档不清产物
                self._send(*_dom(dom_judge.handle_book_reject_set(self, body)))
            elif p == "/judge/book_reject/clear":
                # 撤销整本否掉（旧记录进 history）
                self._send(*_dom(dom_judge.handle_book_reject_clear(self, body)))
            elif p == "/judge/book_archive":
                # 整本否掉之后的一键**归档**（搬进 data/books/，不删任何东西）
                self._send(*_dom(dom_judge.handle_book_archive(self, body)))
            elif p == "/judge/caliber":
                # 改口径（R04/F08）：改值即产新版本，旧版进 history
                self._send(*_dom(dom_judge.handle_judge_caliber_set(self, body)))
            elif p == "/judge/caliber/upgrade":
                # M4 迁移：补登记产出方 / 补新判据（产新版本，旧版进 history）
                self._send(*_dom(dom_judge.handle_judge_caliber_upgrade(self, body)))
            elif p == "/judge/feelings/propose":
                # 第三条证据：模型提案（只收证据；越层自裁 400）
                self._send(*_dom(dom_judge.handle_judge_feelings_propose(self, body)))
            elif p == "/judge/feelings/settle":
                # 第三条证据：作者终裁（GUI-only，名单里另有第二道闸）
                self._send(*_dom(dom_judge.handle_judge_feelings_settle(self, body)))
            elif p == "/judge/caliber/preview":
                # 改口径前的影响面预览（R06）：一个字都不写
                self._send(*_dom(dom_judge.handle_judge_caliber_preview(self, body)))
            elif p == "/judge/export":
                # 导出缺陷单（显式动作）
                self._send(*_dom(dom_judge.handle_judge_export(self, body)))
            elif p == "/chapters/restore":
                # 章节回退：body {n, version} → 从 data/chapters/history/ 恢复
                # 确定性文件操作，同 /outline/restore，同步返回。
                raw_n = body.get("n", body.get("chapter"))
                raw_v = body.get("version")
                if not str(raw_n or "").strip().isdigit():
                    self._send(400, {"error": "n 必填且为章节号"})
                    return
                if not str(raw_v or "").strip().isdigit():
                    self._send(400, {"error": "version 必填且为版本号"})
                    return
                n, ver = int(raw_n), int(raw_v)
                # 2026-11-12（路B 实测）：历史上这里不传 root，restore 用 CWD 相对路径 →
                # `--root` 下回退写到**另一个项目**。现在一律显式传 ROOT。
                ok_r, msg_r = refine_ch_mod.restore_version(n, ver, root=ROOT)
                self._send(200 if ok_r else 400, {"ok": ok_r, "message": msg_r})
            elif p == "/snapshot":
                label = str(body.get("label") or "")
                jid, err = start_job("snapshot", act_snapshot(label))
                self._send(202 if not err else 409, {"error": err} if err else {"job_id": jid})
            elif p == "/config/agent_mode":
                # Agent 模式开关设置（仅 GUI 手动切换，Agent 不得调用）。
                self._send(*_dom(dom_project.handle_config_agent_mode_set(self, body)))
            elif p == "/config/token_limit":
                # 止烧阈值设置（仅 GUI：外部 Agent 不得抬高自己的闸门）。
                self._send(*_dom(dom_project.handle_config_token_limit_set(self, body)))
            elif p == "/budget/resume":
                # 预算熔断恢复（P0-5，仅 GUI）：只清暂停标记，不启动运行。
                self._send(*_dom(dom_project.handle_budget_resume(self)))
            elif p == "/config/agent_spend":
                # 外部 Agent 花销授权（C5，仅 GUI）：授权/撤销。Agent 不得给自己签。
                self._send(*_dom(dom_project.handle_config_agent_spend_set(self, body)))
            elif p == "/config/target_words":
                # 单章字数区间设置（创作决策，非安全闸门；越界值一律 400 拒绝）。
                self._send(*_dom(dom_project.handle_config_target_words_set(self, body)))
            elif p == "/config/punct_fix":
                # 成品标点修复设置（2026-12-06）：创作偏好，非安全闸门；未知键一律 400。
                self._send(*_dom(dom_punct_fix.handle_punct_fix_set(self, body)))
            elif p == "/config/book_fields":
                # 书名/题材/章数写入（创作决策，非安全闸门；非法值一律 400）。
                self._send(*_dom(dom_book_fields.handle_book_fields_set(self, body)))
            elif p == "/config/discuss":
                # 讨论轮设置（创作偏好，非安全闸门；越界值一律 400 拒绝）。
                self._send(*_dom(dom_project.handle_config_discuss_set(self, body)))
            elif p == "/config/enhanced_mode":
                # 加强模式开关写入（与读口同一条漏登记，2026-11-16 一起补上）。
                self._send(*_dom(dom_project.handle_config_enhanced_mode_set(self, body)))
            elif p == "/config/approval_gates":
                # 审批门设置（审批族：只允许 GUI 来源 —— Agent 不得替作者减少确认点）。
                self._send(*_dom(dom_project.handle_config_approval_gates_set(self, body)))
            elif p == "/config/wordlists":
                # 词表设置（创作决策：改的是“哪些词算病灶/合规”，不是安全闸门）。
                self._send(*_dom(dom_project.handle_config_wordlists_set(self, body)))
            elif p == "/config/best_of_n":
                # 多写几版（创作/成本取向；上限 5，越界 400 —— 不许静默截断）
                self._send(*_dom(dom_project.handle_config_best_of_n_set(self, body)))
            elif p == "/config/book_target_words":
                # 全书目标字数（创作决策；写盘走 set_book_fields，保注释 + 备份 + 回读）。
                self._send(*_dom(dom_project.handle_book_target_words_set(self, body)))
            elif p == "/config/title_format":
                # 章标题格式设置（创作决策；必须含 {n}，否则 400）。
                self._send(*_dom(dom_project.handle_config_title_format_set(self, body)))
            elif p == "/config/vault":
                # 填/改/清空库路径（写 system.local.yaml，写完立刻生效）
                self._send(*_dom(dom_project.handle_config_vault_set(self, body)))
            elif p == "/config/vaults/add":
                # 加入库列表（只登记，不切换）
                self._send(*_dom(dom_project.handle_config_vaults_add(self, body)))
            elif p == "/config/vaults/switch":
                # 换当前库（回写当前库排除项 → 切换 → 套用目标库排除项；多库模型下只影响优先级）
                self._send(*_dom(dom_project.handle_config_vaults_switch(self, body)))
            elif p == "/config/vaults/remove":
                # 从列表移出（只删书签，不动笔记文件）
                self._send(*_dom(dom_project.handle_config_vaults_remove(self, body)))
            elif p == "/config/vaults/dirs":
                # 给某个库配五类目录（2026-11-08，0.9.1 验收第 2 条）：
                # 当前库写 local 配置，其余库写 vaults.json（每个库一套）。
                self._send(*_dom(dom_project.handle_config_vaults_dirs_set(self, body)))
            elif p == "/config/vaults/enable":
                # 多库同时读：某库是否参与扫描（当前库不许关）
                self._send(*_dom(dom_project.handle_config_vaults_enable(self, body)))
            elif p == "/config/vaults/model":
                # single / multi（写 system.local.yaml，不进 Git）
                self._send(*_dom(dom_project.handle_config_vaults_model(self, body)))
            elif p == "/briefing/spec":
                # 写前问询台：保存规格书（四类校验 + 备份 + 回读）。创作决策，Agent 可代设。
                self._send(*_dom(dom_briefing.handle_spec_save(self, body)))
            elif p == "/briefing/apply":
                # 规格书 → setting.json。**写设定集 = 定稿动作**，端点内要求 GUI 双因子。
                self._send(*_dom(dom_briefing.handle_apply(self, body)))
            elif p == "/briefing/merge-discuss":
                # 已定稿的书级讨论 → 规格书 brain。同样是**定稿动作**（改创作决策），
                # 端点内要求 GUI 双因子，并列入 agent_guard 禁名单。
                self._send(*_dom(dom_briefing.handle_merge_discuss(self, body)))
            elif p == "/briefing/to-outline":
                # 从零出大纲（2026-12-05）：并进规格书 → 写进设定集 → 跑阶段 1–2。
                # 也是定稿动作（改规格书与设定集），端点内要求 GUI 双因子；
                # 不带 confirm 只跑只读预检，一个字节都不写。
                self._send(*_dom(dom_briefing.handle_to_outline(self, body)))
            elif p == "/qa/generate":
                # 写作讨论问答：让 AI 出题（耗 token；MONEY_ENDPOINTS + NEEDS_MODEL_ENDPOINTS）
                self._send(*_dom(dom_qa.handle_qa_generate(self, body)))
            elif p == "/qa/repose":
                # 写作讨论问答：为一道题重摆一版选项（耗 token）
                self._send(*_dom(dom_qa.handle_qa_repose(self, body)))
            elif p == "/qa/answer":
                # 写作讨论问答：作者六态作答（写记录）—— GUI 双因子 + 禁名单
                self._send(*_dom(dom_qa.handle_qa_answer(self, body)))
            elif p == "/qa/merge":
                # 写作讨论问答：并进书级讨论定稿 / 并进规格书 —— 作者本人点（GUI 双因子）
                self._send(*_dom(dom_qa.handle_qa_merge(self, body)))
            elif p == "/canon/ledger":
                # 写前裁定卡 + 事实台账：保存台账（作者动作；GUI 双因子 + 禁名单）
                self._send(*_dom(dom_canon_ledger.handle_canon_ledger_save(self, body)))
            elif p == "/canon/card":
                # 写前裁定卡 + 事实台账：保存本章裁定卡（作者动作；GUI 双因子 + 禁名单）
                self._send(*_dom(dom_canon_ledger.handle_canon_card_save(self, body)))
            elif p == "/canon/anchor/apply":
                # 锚点动作（P0-3 第三刀）：按 quote+para_hash 原子替换（作者动作；GUI 双因子 + 禁名单）
                self._send(*_dom(dom_canon_ledger.handle_canon_anchor_apply(self, body)))
            elif p == "/canon/anchor/revert":
                # 锚点动作回退（P0-3 第三刀）：单条/批次/轮次（作者动作；GUI 双因子 + 禁名单）
                self._send(*_dom(dom_canon_ledger.handle_canon_anchor_revert(self, body)))
            elif p == "/canon/lock/authorize":
                # 锁定句授权登记（P0-3 第四刀）：证据+裁判源+作者点头（GUI 双因子 + 禁名单）
                self._send(*_dom(dom_canon_ledger.handle_canon_lock_authorize(self, body)))
            elif p == "/canon/anchors":
                # 回归锚界面录入（P0-3 第六刀）：作者动作（GUI 双因子 + 禁名单）
                self._send(*_dom(dom_canon_ledger.handle_canon_anchors_save(self, body)))
            elif p == "/vault/candidates":
                # 存量资料 → 候选词条（2026-12-05）。**只列不写**，Agent 也可调。
                self._send(*_dom(dom_vault_tools.handle_vault_candidates(self, body)))
            elif p == "/vault/export":
                # 候选落地（沙盒 / 导出目录）。写盘动作：GUI 双因子 + agent 禁名单。
                self._send(*_dom(dom_vault_tools.handle_vault_export(self, body)))
            elif p == "/vault/review":
                # 改一条审核状态（待审/已通过/已驳回）。写台账 = 裁决记录，要求 GUI 双因子。
                self._send(*_dom(dom_vault_tools.handle_vault_review_set(self, body)))
            elif p == "/config/vault_dirs":
                self._send(*_dom(dom_vdirs.handle_config_vault_dirs_save(self, body)))
            elif p == "/config/vault_skip_dirs":
                # 扫描排除项设置（创作决策：哪些目录算正典）；只写 system.local.yaml。
                self._send(*_dom(dom_project.handle_config_vault_skip_dirs(self, body)))
            elif p == "/config/writing_presets/save":
                # 保存/覆盖一套写作预设（创作决策；未知键一律 400 并列出可选键）。
                self._send(*_dom(dom_project.handle_writing_presets_save(self, body)))
            elif p == "/config/writing_presets/apply":
                # 切换预设：校验 → 留 history → 定向写回 project.yaml（含备份+回读）。
                self._send(*_dom(dom_project.handle_writing_presets_apply(self, body)))
            elif p == "/writing_rules":
                # 作品级写作约束保存（创作决策：Agent 可代设；空 = 清空）。
                self._send(*_dom(dom_project.handle_writing_rules_save(self, body)))
            elif p == "/skills/create":
                # 新建一份导入的写法（创作决策；写完仍“未确认”，确认才注入）。
                self._send(*_dom(dom_project.handle_skills_create(self, body)))
            elif p == "/skills/approve":
                # 看过全文后确认（记 sha；文件改过需重看）。
                self._send(*_dom(dom_project.handle_skills_approve(self, body)))
            elif p == "/skills/binding":
                # 启用/停用 + 绑定阶段（write / revise）。
                self._send(*_dom(dom_project.handle_skills_binding(self, body)))
            elif p == "/skills/delete":
                # 移到回收目录（不删）。
                self._send(*_dom(dom_project.handle_skills_delete(self, body)))
            elif p == "/factory/preset/apply":
                # 铺设出厂预设（破坏性，会归档当前项目）：GUI 双因子，Agent 拒。
                self._send(*_dom(dom_project.handle_factory_preset_apply(self, body)))
            elif p == "/config/style_reference":
                # 范文正文保存（创作决策，非安全闸门；空字符串 = 清空）。
                self._send(*_dom(dom_project.handle_config_style_reference_set(self, body)))
            elif p == "/style/sample_consent":
                # 记录/撤回样例稿使用声明（2026-10-29）：撤回后保存重新被拦。
                self._send(*_dom(dom_project.handle_style_sample_consent_set(self, body)))
            elif p == "/config/style_rule":
                # 选文风规格（R22 拆锁）：空 = 不注入
                self._send(*_dom(dom_project.handle_config_style_rule_set(self, body)))
            elif p == "/config/word_template":
                # Word 成品模板选择/恢复默认（件五 GUI 入口，定向改写 project.yaml）。
                self._send(*_dom(dom_project.handle_config_word_template_set(self, body)))
            elif p == "/env/set":
                # 2026-11-25 移除：墨坊不再持有任何 API Key。凭据归 DSH 的 profile。
                self._send(410, {"ok": False,
                                 "error": "该能力已移除：墨坊不再写入 API Key；"
                                          "凭据请在 DSH 的 headless profile 里配置"})
            elif p == "/config/engine":
                self._send(*_dom(dom_config_write.handle_config_engine(self, body)))
            elif p == "/config/provider":
                # 2026-11-25 移除：角色绑哪个 provider 由 DSH 决定，墨坊不再管这件事。
                self._send(410, {"ok": False,
                                 "error": "该能力已移除：服务商由 DSH 决定，墨坊不再分配"})
            elif p == "/project/archive":
                name = str(body.get("name") or "").strip()
                force = bool(body.get("force"))
                if not name:
                    self._send(400, {"error": "name 必填"})
                    return
                # 护栏：覆盖同名归档前强制快照（防止数据丢失）
                if force:
                    try:
                        sb_mod_will_overwrite = (sb_mod.BOOKS_DIR / sb_mod.sanitize(name)).exists()
                        if sb_mod_will_overwrite:
                            from snapshot import snapshot as _snap
                            _snap(f"archive_overwrite_{name}")
                    except Exception:
                        pass
                ok, msg = sb_mod.archive(name, yes=bool(body.get("yes")), force=force)
                self._send(200 if ok else 400, {"ok": ok, "message": msg})
            elif p == "/project/restore":
                name = str(body.get("name") or "").strip()
                if not name:
                    self._send(400, {"error": "name 必填"})
                    return
                ok, msg = sb_mod.restore(name, yes=bool(body.get("yes")))
                # 从设定库带入缺失设定（2026-12-06）：作者要的“换书不用重新导设定”。
                # 失败不把恢复判成失败（书已经在工作区了），只把原因写进回执。
                if ok and body.get("import_vault"):
                    try:
                        import obsidian_integrate as _oi
                        st = _oi.merge_vault_into_setting(root=ROOT)
                        if st.get("empty_source"):
                            msg += "；设定库没有可带入的条目（可能五类目录还没指）"
                        else:
                            msg += ("；从设定库带入：新增 %d 条、补空 %d 处、分歧 %d 处"
                                    % (st["added_count"], st["filled_count"],
                                       st["conflict_count"]))
                    except ValueError as e:
                        msg += "；未带入设定库内容（%s）" % str(e)[:80]
                    except Exception as e:                   # noqa: BLE001
                        msg += "；设定库合并不成功：%s" % (type(e).__name__ + ": "
                                                          + str(e)[:60])
                self._send(200 if ok else 400, {"ok": ok, "message": msg})
            elif p == "/project/archive/delete":
                # 删除归档（默认进回收站）；守卫与业务都在域模块，这里只转发。
                self._send(*_dom(dom_project.handle_archive_delete(self, body)))
            elif p == "/factory/clean":
                # 清理出厂样例（confirm 护栏 + 服务端重新检测 + 只动 materials/）。
                self._send(*_dom(dom_factory.handle_factory_clean(self, body)))
            elif p == "/factory/project/reset":
                # 出厂测试项目一键还原（GUI 双因子 + confirm + 三重自检）。
                self._send(*_dom(dom_factory.handle_factory_project_reset(self, body)))
            elif p == "/ask":
                # Agent 提问（落在 data/state/questions.json）
                self._send(*_dom(dom_ask.handle_ask(self, body)))
            elif p == "/ask/answer":
                # **作者**回答（GUI-only；Agent 自问自答等于没有通道）
                self._send(*_dom(dom_ask.handle_ask_answer(self, body)))
            elif p == "/plan/propose":
                # 规划四态状态机（丙0）提案（agent 可提案，不可自选）
                self._send(*_dom(dom_plan.handle_propose(self, body)))
            elif p == "/plan/select":
                # 规划四态状态机（丙0）用户选中（Agent 模式下禁用）
                if not trusted_gui and agent_guard.agent_mode_enabled(load_all()[0] or {}):
                    self._send(403, {"ok": False,
                                     "error": "Agent 模式禁用：规划选择权归用户"})
                    return
                self._send(*_dom(dom_plan.handle_select(self, body)))
            elif p == "/plan/write":
                # 规划四态状态机（丙0）写进正文（用户专属）
                self._send(*_dom(dom_plan.handle_write(self, body)))
            elif p == "/plan/drop":
                # 规划四态状态机（丙0）丢弃（用户专属）
                self._send(*_dom(dom_plan.handle_drop(self, body)))
            elif p == "/plan/revive":
                # 规划四态状态机（丙0）复活（用户专属）
                self._send(*_dom(dom_plan.handle_revive(self, body)))
            elif p == "/plan/back":
                # 反悔：已采用 → 构想（画布上把卡片拖回去）。用户专属。
                self._send(*_dom(dom_plan.handle_back(self, body)))
            elif p == "/project/create":
                # 一键新建项目：归档当前 → 初始化空工作区 → 写 project.yaml
                # 护栏：写前快照（与 /project/init 一致），失败不落地
                ok, msg = act_project_create(
                    body.get("name"), body.get("genre") or body.get("type"),
                    body.get("chapters"), body.get("style_notes"),
                    body.get("author"),
                    archive_current=bool(body.get("archive_current", True)),
                    force=bool(body.get("force")),
                    # 向导第 0 步已铺设预设 → 工作区就是新项目，别再归档清空
                    preset_applied=bool(body.get("preset_applied")),
                    # 从设定库带入（默认关；界面勾选默认开时显式传 true）
                    import_vault=bool(body.get("import_vault")),
                )
                self._send(200 if ok else 400, {"ok": ok, "message": msg}
                           if ok else {"ok": False, "error": msg})
            elif p == "/project/init":
                # 首次启动向导用的初始化：现在也真正写入 project.yaml 的书名/类型/章数
                # （此前只 init_empty，向导填的信息被静默丢弃 → 用户以为存了其实没存）
                try:
                    from snapshot import snapshot as _snap
                    _snap("init_empty")
                except Exception:
                    pass
                if str(body.get("name") or "").strip():
                    ok, msg = act_project_create(
                        body.get("name"), body.get("genre") or body.get("type"),
                        body.get("chapters"), body.get("style_notes"),
                        body.get("author"),
                        archive_current=bool(body.get("archive_current", True)),
                        force=True,
                    )
                else:
                    ok, msg = sb_mod.init_empty()
                # 向导第二步的“运行引擎”选择（2026-11-05，卡片 -029）：
                # 默认值隐式继承她的 hermes，导致第一次跑就 10 分钟起步；让作者在向导里
                # 明确选一次，并把每档的代价写在界面上。写配置必须走定向改写（保注释）。
                eng = str(body.get("engine") or "").strip().lower()
                if ok and eng:
                    if eng not in ("self", "direct", "hermes", "dsh"):
                        ok, msg = False, ("引擎取值不合法：" + eng
                                          + "（可选 self / direct / hermes / dsh）")
                    else:
                        try:
                            from utils.config_io import set_section_scalars
                            # 顶层键要传**空元组**：传 "" 会被当成“名为空字符串的段”，
                            # 写出来的 YAML 解析不回顶层（本项目踩过同类坑）。
                            eok, emsg = set_section_scalars(
                                (), {"engine": eng},
                                path=ROOT / "config" / "system.yaml")
                            if not eok:
                                ok, msg = False, ("书籍信息已保存，但引擎没写进去："
                                                  + str(emsg))
                        except Exception as e:                     # noqa: BLE001
                            ok, msg = False, ("书籍信息已保存，但引擎没写进去："
                                              + str(e))
                self._send(200 if ok else 400, {"ok": ok, "message": msg}
                           if ok else {"ok": False, "error": msg})
            # ---- 审稿→修稿闭环 ----
            elif p == "/review/run":
                jid, err = start_job("review", act_review_run())
                self._send(202 if not err else 409, {"error": err} if err else {"job_id": jid})
            elif p == "/batch_refine/run":
                self._send(*_dom(dom_review_actions.handle_batch_refine_run(self, body)))
            elif p == "/auto_rewrite/run":
                self._send(*_dom(dom_review_actions.handle_auto_rewrite_run(self, body)))
            elif p == "/appearances/refresh":
                # 确定性重算，零成本，可放心给按钮
                jid, err = start_job("appearances", act_appearances_refresh())
                self._send(202 if not err else 409, {"error": err} if err else {"job_id": jid})
            elif p == "/prompts/save":
                name = str(body.get("name") or "")
                content = body.get("content")
                if not prompt_name_ok(name):
                    self._send(400, {"ok": False, "error":
                        "文件名不在白名单: " + name + "（须匹配 prompts/stage[1-7]_*.md，禁止 ../）"})
                    return
                ok, res = save_prompt(name, content)
                if ok:
                    res["ok"] = True
                    self._send(200, res)
                else:
                    self._send(400, {"ok": False, "error": str(res)})
            elif p == "/prompts/restore":
                # 从 prompts/history/ 回滚模板（复用 save_prompt，备份链保持连续）
                self._send(*_dom(dom_runtime.handle_prompts_restore(self, body)))
            elif p == "/prompts/factory_restore":
                # 还原出厂默认（读 prompts/factory/，仍经 save_prompt 落盘 → 也进备份链）
                self._send(*_dom(dom_runtime.handle_prompts_factory_restore(self, body)))
            elif p == "/config/style_notes":
                self._send(*_dom(dom_config_write.handle_config_style_notes(self, body)))
            elif p == "/config/form":
                # 文体写入（book.form）：只允许 FORMS 里的值，写后回读校验。
                self._send(*_dom(dom_project.handle_config_form_set(self, body)))
            elif p == "/truncated/adopt":
                # 采纳残稿为草稿（2026-10-20）：写进 raw 并打侧车标记，
                # 完成判定仍为“未完成”——采纳不等于完成。
                self._send(*_dom(dom_runtime.handle_truncated_adopt(self, body)))
            elif p == "/truncated/clear":
                # “已补齐”：清掉该章残稿标记，恢复正常完成判定
                self._send(*_dom(dom_runtime.handle_truncated_clear(self, body)))
            elif p == "/foreshadow/status":
                # 伏笔三态拍板（closed/abandoned 必须写理由）
                self._send(*_dom(dom_runtime.handle_foreshadow_status(self, body)))
            elif p == "/foreshadow/evidence":
                # 记埋点原句（供一致性检查回正文逐字核对）
                self._send(*_dom(dom_runtime.handle_foreshadow_evidence(self, body)))
            elif p == "/foreshadow/evidence/void":
                # 作废已锚定的埋点原句（必须写原因；不改原引文与锚点）
                self._send(*_dom(dom_runtime.handle_foreshadow_evidence_void(self, body)))
            elif p == "/foreshadow/ledger/create":
                # 新建伏笔账目（初始已计划）
                self._send(*_dom(dom_runtime.handle_foreshadow_ledger_create(self, body)))
            elif p == "/foreshadow/ledger/evidence":
                # 给伏笔记埋设/收回证据（先回正文逐字核对再写锚点）
                self._send(*_dom(dom_runtime.handle_foreshadow_ledger_evidence(self, body)))
            elif p == "/foreshadow/ledger/evidence/void":
                # 作废伏笔证据（必须写原因；原锚点不改）
                self._send(*_dom(dom_runtime.handle_foreshadow_ledger_evidence_void(self, body)))
            elif p == "/foreshadow/ledger/status":
                # 按固定路线切换伏笔状态
                self._send(*_dom(dom_runtime.handle_foreshadow_ledger_status(self, body)))
            elif p == "/foreshadow/ledger/scope":
                # 标记/取消一个范围（卷/篇/场景）已写完，供超期清单判定
                self._send(*_dom(dom_runtime.handle_foreshadow_ledger_scope(self, body)))
            elif p == "/chapter_records/events":
                # 作者确认后保存章后事件（证据锚点 + 相关实体编号）
                self._send(*_dom(dom_chapter_records.handle_chapter_records_event(self, body)))
            elif p == "/chapter_records/reports":
                # 作者确认后保存章报告（版本号/上一版编号服务端生成）
                self._send(*_dom(dom_chapter_records.handle_chapter_records_report(self, body)))
            elif p == "/chapter_records/state-changes":
                # 作者确认后保存状态变化（心理 / 物品归属 / 人物关系）
                self._send(*_dom(dom_chapter_records.handle_chapter_records_state_change(self, body)))
            elif p == "/chapter_records/void":
                # 作废一条章后记录（必须写原因，不改原记录）
                self._send(*_dom(dom_chapter_records.handle_chapter_records_void(self, body)))
            elif p == "/world_rule_cards/draft":
                # 从现有规则条目生成世界规则草稿（待作者确认）
                self._send(*_dom(dom_rule_cards.handle_world_rule_cards_draft(self, body)))
            elif p == "/world_rule_cards/confirm":
                # 作者确认一条规则草稿（之后才进写作上下文）
                self._send(*_dom(dom_rule_cards.handle_world_rule_cards_confirm(self, body)))
            elif p == "/world_rule_cards/discard":
                # 放弃一条规则草稿
                self._send(*_dom(dom_rule_cards.handle_world_rule_cards_discard(self, body)))
            elif p == "/layered_cards/planning":
                # 作者确认后保存卷/篇/场景规划卡
                self._send(*_dom(dom_layered_cards.handle_layered_cards_planning(self, body)))
            elif p == "/layered_cards/entity_state":
                # 作者确认后保存角色/势力分卷状态卡
                self._send(*_dom(dom_layered_cards.handle_layered_cards_entity_state(self, body)))
            elif p == "/layered_cards/chapter_scope":
                # 作者确认后设置某章的当前段（卷/篇/场景 + 参与实体）
                self._send(*_dom(dom_layered_cards.handle_layered_cards_chapter_scope(self, body)))
            elif p == "/chapter_check/run":
                # 章后检查：单轮 checker 模型（后台 job）；只返回疑点，不写记录
                self._send(*_dom(dom_chapter_check.handle_chapter_check_run(self, body)))
            elif p == "/consistency/baseline":
                # 存对比起点（只写 data/state/consistency_baseline.json，旧文件先备份）
                self._send(*_dom(dom_runtime.handle_consistency_baseline(self, body)))
            elif p == "/handoff/export":
                # 交接稿导出（确定性拼装，零 token，只写 data/handoff/）
                self._send(*_dom(dom_runtime.handle_handoff_export(self, body)))
            elif p == "/review/comment":
                self._send(*_dom(dom_review_actions.handle_review_comment(self, body)))
            elif p == "/review/decisions" and self.command == "POST":
                self._send(*_dom(dom_review_actions.handle_review_decisions_save(self, body)))
            elif p == "/materials/import_tavern":
                # 酒馆角色卡 / 世界书导入（只写 materials/raw，同名不覆盖）
                self._send(*_dom(dom_materials.handle_materials_import_tavern(self, body)))
            elif p == "/materials/add":
                # 添加素材：从外部路径复制到 raw/  (body: {src_path, overwrite?})
                src_path = str(body.get("src_path") or "").strip()
                overwrite = bool(body.get("overwrite", False))
                if not src_path:
                    self._send(400, {"ok": False, "error": "src_path 必填"})
                    return
                try:
                    from utils.materials_manager import MaterialsManager
                    mm = MaterialsManager(ROOT / "materials" / "raw")
                    res = mm.add_from_path(src_path, overwrite=overwrite)
                    res["ok"] = True
                    self._send(200, res)
                except Exception as e:
                    self._send(400, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]})
            elif p == "/materials/new":
                # 新建素材文件  (body: {name, content?})
                name = str(body.get("name") or "").strip()
                content = str(body.get("content") or "")
                if not name:
                    self._send(400, {"ok": False, "error": "name 必填"})
                    return
                try:
                    from utils.materials_manager import MaterialsManager
                    mm = MaterialsManager(ROOT / "materials" / "raw")
                    res = mm.create_new(name, content)
                    res["ok"] = True
                    self._send(200, res)
                except Exception as e:
                    self._send(400, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]})
            elif p == "/materials/save":
                self._send(*_dom(dom_materials_write.handle_materials_save(self, body)))
            elif p == "/materials/decision":
                # 作者批量判定素材（P0，2026-12-27）：采用/存疑/否决/清除。
                # 端点内部 GUI 双因子；外部 Agent 只能读 list/receipt。
                self._send(*_dom(dom_materials.handle_materials_decision(self, body)))
            elif p == "/materials/screen":
                # 起一个后台 AI 初筛（P1）：只产冲突/噪音候选；不自动判否。
                self._send(*_dom(dom_materials.handle_materials_screen_start(self, body)))
            elif p == "/materials/delete":
                # 删除素材（body: {name} 或 {names:[...], confirm:true}）
                # 2026-11-05：改走归档回收站（可撤回）；单条沿用老形状。
                self._send(*_dom(dom_materials.handle_materials_delete(self, body)))
            elif p == "/pool/build":
                # 重建旧段落索引（零 token）：只读归档书档，只写 data/paragraph_pool/index.json
                self._send(*_dom(dom_materials.handle_pool_build(self, body)))
            elif p == "/materials/move":
                # 批量移动（结构化卡片 ↔ 原始碎片），可撤回
                self._send(*_dom(dom_materials.handle_materials_move(self, body)))
            elif p == "/materials/undo":
                # 撤回最近一步（移动搬回原目录 / 删除从回收站搬回）
                self._send(*_dom(dom_materials.handle_materials_undo(self, body)))
            elif p == "/materials/remerge":
                self._send(*_dom(dom_materials_write.handle_materials_remerge(self, body)))
            elif p == "/scraps/save":
                self._send(*_dom(dom_scraps_write.handle_scraps_save(self, body)))
            elif p == "/scraps/delete":
                self._send(*_dom(dom_scraps_write.handle_scraps_delete(self, body)))
            elif p == "/scraps/promote":
                self._send(*_dom(dom_scraps_write.handle_scraps_promote(self, body)))
            elif p == "/proofread/run":
                # 校对（stage 5.5，确定性 + 可选 LLM）。默认 dry_run=false（确定性部分零成本）
                scope = body.get("scope")
                use_llm = bool(body.get("llm") or body.get("use_llm"))
                dry_run = bool(body.get("dry_run", False))
                if scope not in (None, "", "raw", "checked", "refined"):
                    self._send(400, {"error": "scope 只能是 raw / checked / refined"})
                    return
                report_path = str(body.get("report")
                                  or (ROOT / "data" / "outline" / "proofread_report.json"))
                jid, err = start_job("proofread", act_proofread_run(
                    scope or None, report_path, use_llm, dry_run))
                self._send(202 if not err else 409,
                           {"error": err} if err else {"job_id": jid, "message": "校对已提交"})
            elif p == "/style/analyze":
                # 文风分析：对范文 / 指定文本 / 指定章节求特征，可选与某章对比求偏差。
                # “未配置范文”“范文文件缺失”属正常状态（soft），返回 200 让 GUI 展示引导，
                # 只有请求本身不合法（source 非法 / 缺 path / 章号不存在）才 400。
                try:
                    payload = act_style_analyze(body)
                    ok = payload.get("ok") or payload.get("soft")
                    self._send(200 if ok else 400, payload)
                except Exception as e:      # noqa: BLE001
                    self._send(500, {"ok": False,
                                     "error": type(e).__name__ + ": " + str(e)[:200]})
            elif p == "/book/split":
                # 拆书 / 章节节奏：确定性，直接同步返回（大文件有上限保护）
                path = str(body.get("path") or "").strip()
                if not path:
                    self._send(400, {"ok": False, "error": "path 必填（待拆分的文本文件路径）"})
                    return
                try:
                    ok, msg, result = book_split_mod.analyze_file(
                        path, emit=bool(body.get("emit")))
                    if not ok:
                        self._send(400, {"ok": False, "error": msg})
                        return
                    self._send(200, {"ok": True, "message": msg,
                                     "path": "data/state/book_pacing.json",
                                     "result": result})
                except Exception as e:      # noqa: BLE001
                    self._send(500, {"ok": False,
                                     "error": type(e).__name__ + ": " + str(e)[:200]})
            elif p in ("/models/add", "/models/switch",
                       "/providers/save", "/providers/remove", "/env/set"):
                # 2026-11-25 移除（作者定案）：墨坊不再自带模型调用，也不持有 Key。
                # 模型 / 服务商 / 凭据统一由 DSH 自己的 profile 决定，这里没有可写的东西。
                # 不静默改成 200（那会让调用方以为写成功了），也不 404（那是"路径写错"的意思）：
                # 410 = 这个能力已经不存在，并说清去哪改。
                self._send(410, {"ok": False,
                                 "error": "该能力已移除：墨坊不再配置模型 / 服务商 / API Key，"
                                          "请改 DSH 的 profile（headless 档）"})
            elif p == "/export/markdown":
                # 实现已迁至 nf_api_domains.post_misc（P2 拆分）；此处只做转发。
                self._send(*_dom(dom_post_misc.handle_export_markdown(self, body)))
            elif p == "/export/word":
                # Word 成品导出（导出面板“双格式/仅 Word”；复用 stage7 转换，不写进度）
                self._send(*_dom(dom_post_misc.handle_export_word(self, body)))
            else:
                self._send(404, {"error": "未知路径 " + p})
        except (ValueError, TypeError) as e:
            self._send(400, {"error": "参数错误: " + str(e)[:120]})
        except Exception as e:
            self._send(500, {"error": type(e).__name__ + ": " + str(e)[:200]})


def port_busy_hint(host, port, probe=None):
    """端口绑定失败时给**可行动**的一段话（纯函数 + 可注入探测，单测友好）。

    为什么值得单独立一段（产品池欠账“端口占用无处理”，2026-10-11 收口）：
    `ThreadingHTTPServer` 绑不上端口会直接抛 OSError 裸堆栈（Windows 上是
    WinError 10048），用户只看到一行英文异常 —— 既不知道谁占着端口，也不知道
    下一步做什么。这里把它翻成两句人话：占位者是谁（能探测到就报它的项目根）、
    以及两条处置路径（GUI 重启后端 / 命令行换端口）。

    探测只打本机这两个只读端点，1.5s 超时；**探测失败不影响提示主干**（拿不到
    就退化成“被其他进程占用”+ 查占用者的命令）。`probe` 可注入以便单测离线跑。
    """
    if probe is None:
        def _default_probe(url):
            from urllib.request import urlopen
            with urlopen(url, timeout=1.5) as r:
                return r.read().decode("utf-8", "replace")
        probe = _default_probe
    base = "http://%s:%d" % (host, port)
    from urllib.error import HTTPError
    try:
        probe(base + "/health")
    except HTTPError:
        # 有服务在应答、但端点不是我们的 → 别把它说成“没服务”
        return ("该端口上有一个 HTTP 服务在应答，但它不是绒花墨坊（/health 无回应）。"
                " 处置：命令行改用别的端口：python scripts/nf_api.py --port <其他端口>")
    except Exception:                                     # noqa: BLE001
        return ("该端口没有服务在响应（/health 不通）→ 被其他进程占用；"
                " 查占用者：netstat -ano | findstr :%d；"
                " 若占位者不是绒花墨坊，可改用别的端口："
                "python scripts/nf_api.py --port <其他端口>" % port)
    root = ""
    try:
        about = json.loads(probe(base + "/about") or "{}")
        if isinstance(about, dict):
            root = str(about.get("project_root") or "")
    except Exception:                                     # noqa: BLE001
        root = ""
    msg = "该端口上已经有另一个绒花墨坊 API 在跑"
    if root:
        msg += "（project_root=" + root + "）"
    msg += ("。处置：GUI 侧“设置 → 诊断与调试 → 重启后端 API”会先清掉占用者；"
            "命令行改用别的端口：python scripts/nf_api.py --port <其他端口>")
    return msg


def _tcp_listening(host, port, timeout=0.5):
    """端口上是否**有人在听**（独立于 HTTP 语义）。

    返回 True=在听 / False=明确拒绝（无监听者） / True=超时拿不准。
    拿不准时一律按“有人”处理 —— 宁可报一次占用，也不能静默双绑
    （Windows 上 `SO_REUSEADDR=1` 的二次绑定会**成功**，这才是本欠账的真身：
    不是抛裸堆栈，而是两个服务抢一个端口、请求被随机分流）。
    """
    import socket
    s = socket.socket()
    s.settimeout(timeout)
    try:
        s.connect((host, port))
        return True
    except ConnectionRefusedError:
        return False
    except OSError:
        return True                     # 超时 / 其他错 → 按有人处理（fail-safe）
    finally:
        s.close()


def bind_or_explain(host, port, server_cls=None, handler=None, listening=None):
    """绑定 HTTP 服务；**被占时返回人话字符串**，成功返回已绑定的 server。

    调用方只需判类型：`str` = 失败原因（打印 + 退出码 1），否则就是 server。

    为什么不能只靠 `except OSError`（2026-10-11 实机复现）：`ThreadingHTTPServer`
    继承 `HTTPServer.allow_reuse_address = 1`，Windows 上带 SO_REUSEADDR 的二次
    绑定**直接成功** —— 我拿正被占用的 8765 复现时，新实例没报错而是挂住陪跑。
    所以顺序改成：

    1. **先严格绑定**（子类把 `allow_reuse_address` 关掉）：有活跃监听者 → 立刻
       EADDRINUSE，零网络往返；
    2. 严格失败 → TCP 连一下判是“真有人”还是 TIME_WAIT 残留：前者给提示，
       后者（刚重启过、无监听者）放宽重绑一次，保证快速重启不被误伤；
    3. 两者都失败 → 仍给提示，并把底层错误带上。

    三个分支全部可注入（`server_cls` / `handler` / `listening`），单测离线跑。
    """
    server_cls = server_cls or ThreadingHTTPServer
    handler = handler or Handler
    if listening is None:
        listening = lambda: _tcp_listening(host, port)            # noqa: E731

    class _Strict(server_cls):
        allow_reuse_address = False

    try:
        return _Strict((host, port), handler)
    except OSError:
        if listening():
            return port_busy_hint(host, port)
        try:
            return server_cls((host, port), handler)              # TIME_WAIT：放宽重绑
        except OSError as e2:
            return port_busy_hint(host, port) + "（严格/放宽绑定均失败：%s）" % e2


def main():
    # 控制台输出安全网：本服务的 stdout 由 GUI（Electron spawn）以管道捕获，
    # 管道下 Python 用本地编码（cp936），而本文件里就有 ⚠️ 这类不在 GBK 的字符
    # → 一行日志就能让服务在启动/报错路径上崩掉（见 utils/console.py 的实测记录）。
    from utils.console import ensure_utf8_stdout
    ensure_utf8_stdout()
    parser = argparse.ArgumentParser(description="NovelForge 本地 API（GUI 化 P0 + 流式输出）")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--root", default=os.environ.get("NF_ROOT"),
                        help="数据根目录（覆盖 NF_ROOT）")
    parser.add_argument("--allow-fake", action="store_true",
                        help="测试模式：stage/refine 用 FakeClient（无 LLM）")
    parser.add_argument("--parent-pid", type=int, default=0,
                        help="由 MCP 桥代拉时传入：父进程退出后本服务自停")
    args = parser.parse_args()
    # ---- 项目根存在性校验（2026-10-11 工单 P0-3）----
    # NF_ROOT / --root 指向不存在的目录 → 启动即人话报错退出。不拦的实测后果：
    # 服务照常起来、/state 一路 AttributeError 裸抛 500，排障的人看不到"根就不对"这个真因。
    if args.root:
        _root_arg = Path(args.root).expanduser()
        if not _root_arg.is_dir():
            _src = ("--root 参数" if any(a == "--root" or a.startswith("--root=")
                                         for a in sys.argv[1:]) else "NF_ROOT 环境变量")
            print(f"[nf_api] 启动失败：项目根不存在：{_root_arg}（来源：{_src}）")
            print("[nf_api] 处置：改指向真实项目目录；或去掉该参数回到默认解析"
                  "（打包态=%APPDATA% 工作区 / 源码态=仓库根）。")
            sys.exit(1)
    if args.root:
        os.environ["NF_ROOT"] = str(args.root)
        # 走 _set_root：它同时刷新 GLOBAL / HISTORY_DIR 等派生常量，
        # 只 `global ROOT` 会留下指向旧项目的路径（详见 _set_root docstring）。
        _set_root(args.root)
    # ---- 书稿数据结构迁移（C3 升级断崖）----
    # 代码与提示词由 Electron 的 seedWorkspace 刷新（.seed-version），而 data/
    # 从不被碰 —— 可新版一旦改了数据结构，旧书稿就成了“没人保证读得懂”的东西。
    # 所以在**服务起来之前**对齐结构：能自动迁的就迁（先快照后动手，丙3 契约），
    # 迁不动 / 数据比代码新 → 拒绝启动。
    # 契约（utils/workspace_migrate）：ok=False 时**不许继续** —— 拿旧代码去写
    # 新书稿，坏的是用户唯一那份数据；停在这里至少还留着完整快照。
    try:
        from utils.workspace_migrate import ensure as _wm_ensure
        _wm_ok, _wm_rep = _wm_ensure(ROOT)
        if not _wm_ok:
            print("[nf_api] 启动失败：书稿数据结构检查未通过（原因见上面的 [migrate] 行）。")
            print("[nf_api] 处置：python scripts/data_migrate.py 看状态；"
                  "数据比代码新时升级程序，或 python scripts/snapshot.py --restore <快照> --yes 回退。")
            # 退出码 5 专用于“数据结构拒绝”：2 已被 orchestrator 占用（预算熔断），
            # 共用一个码会让日志里的失败原因无法分辨。
            sys.exit(5)
    except Exception as _wm_e:                              # noqa: BLE001
        print(f"[nf_api] 数据结构检查跳过（不影响启动）: {_wm_e}")
    if args.allow_fake:
        os.environ["NF_API_ALLOW_FAKE"] = "1"
        global ALLOW_FAKE
        ALLOW_FAKE = True
    # 日志轮转（config.system.yaml → logging.rotate_days，此前是死配置）。
    # 必须在服务启动前跑：Electron 以 append 模式无界追加 nf_api 的 stdout，
    # 长跑会把日志撑到几百 MB。轮转失败绝不阻断启动（run_log 内部已兜底）。
    try:
        from utils.run_log import rotate_if_needed, load_logging_cfg
        # 复用 load_all()：它已带 seedWorkspace 竞态重试，比裸读更稳
        _cfg, _ = load_all()
        _lvl, _days = load_logging_cfg(_cfg)
        _rr = rotate_if_needed(_cfg)
        print(f"[nf_api] 日志: level={_lvl} rotate_days={_days} → {_rr['reason']}")
    except Exception as _e:                                 # noqa: BLE001
        print(f"[nf_api] 日志轮转检查跳过（不影响服务）: {_e}")
    # 端口占用不再裸抛、更不许静默双绑（产品池“端口占用无处理”收口，2026-10-11）：
    # Windows 上 allow_reuse_address=1 会让二次绑定**成功**（实机复现：新实例陪跑、
    # 请求被随机分流），所以绑定走 bind_or_explain —— 先严格绑定，被占才退提示。
    _bound = bind_or_explain(args.host, args.port)
    if isinstance(_bound, str):
        print("[nf_api] 启动失败：端口 %d 不可用" % args.port)
        print("[nf_api] " + _bound)
        sys.exit(1)
    httpd = _bound
    print("[nf_api] NovelForge API 服务 → http://" + args.host + ":" + str(args.port)
          + "  (allow_fake=" + str(ALLOW_FAKE) + ")")
    # ---- MCP Server (P3: MCP agent layer) ----
    mcp_started = False
    try:
        from nf_mcp import MCPServer as _MCPServer
        mcp_port = int(os.environ.get("NF_MCP_PORT", "8766"))
        mcp_srv = _MCPServer(host=args.host, port=mcp_port,
                              http_host=args.host, http_port=args.port)
        mcp_srv.start()
        mcp_started = True
        print(f"[nf_api] MCP 服务 → tcp://{args.host}:{mcp_port}")
    except Exception as _e:                                 # noqa: BLE001
        _hint = ""
        if isinstance(_e, OSError):
            _hint = "（8766 多半被另一个 nf_api 占着 → 按 8765 的占用提示先处置）"
        print(f"[nf_api] MCP 服务启动跳过（不影响 HTTP）: {_e}{_hint}")
    # ---- 端点列表 ----
    print("[nf_api] 端点: /health /state /about /agent/runs /models /stage/{n}/run /stages/run /import/docx /stage/skip /logs/tail /stream/{job_id} /stop /jobs/{id} /approve /reject /refine/* /outline/* /snapshot /costs/prompts/* /config/style_notes /materials/* /project/*")
    if mcp_started:
        print(f"[nf_api] MCP 工具: {', '.join(t['name'] for t in __import__('nf_mcp').MCP_TOOLS)}")
    if args.parent_pid:
        try:
            from utils.parent_watch import start_parent_watchdog
            start_parent_watchdog(args.parent_pid)
        except Exception as _e:                             # noqa: BLE001
            print(f"[nf_api] 父进程回收未启用（不影响服务）: {_e}")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    if mcp_started:
        mcp_srv.stop()


if __name__ == "__main__":
    main()
