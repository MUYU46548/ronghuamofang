# -*- coding: utf-8 -*-
"""NovelForge 主调度器（orchestrator）。

职责（架构文档 v2 2.2/2.3）：
- 加载 config/system.yaml + config/project.yaml；
- 初始化 progress.json / runs.db / cost_tracker；
- 按序执行阶段 1→7，跳过已完成（断点续跑）；
- 阶段 2 审批门：未 approved 时下游不启动；
- 预算熔断：cost 状态 pause 时停止全部调度。

用法：
  python scripts/orchestrator.py               # 全流程（断点续跑）
  python scripts/orchestrator.py --from 4      # 从阶段4开始
  python scripts/orchestrator.py --stage 7     # 只跑阶段7

退出码：
  0 = 全部完成
  1 = 阶段失败（gates.pause_on_failure 时暂停）
  2 = 预算熔断
  3 = 等待审批 / 等待审阅
  4 = 用户中断（GUI“停止”）
"""
import argparse
import os
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# 解释器守卫（必须先于一切 utils.* 导入）：裸 python 缺 PyYAML 时切 .venv 重跑，
# 切不动则给可行动报错 —— 详见 utils/interp_guard 模块文档。
from utils.interp_guard import ensure_working_python, missing_yaml_hint

if not ensure_working_python("scripts/orchestrator.py"):
    sys.stderr.write("[orchestrator] 启动被解释器守卫拦下：" + missing_yaml_hint() + "\n")
    raise SystemExit(1)

from utils.progress_manager import ProgressManager
from utils.stage_artifacts import missing_artifacts
from utils.stage_select import (mutual_exclusion_error, parse_stages,
                                preflight_lines, stage_order)
from utils.db import RunDB
from utils.cost_tracker import CostTracker
from utils.config_io import load_pipeline_config
from utils.engine import resolve_engine
from utils import error_contract
from utils import liveness
from utils import book_cost

import stage1_consolidate as s1
import stage2_outline as s2
import stage3_chapter_outline as s3
import stage4_writing as s4
import stage5_check as s5
import stage6_polish as s6
import stage7_convert as s7
import stage8_markdown_export as s8
import snapshot as snap

STAGES = {1: s1, 2: s2, 3: s3, 4: s4, 5: s5, 6: s6, 7: s7, 8: s8}

# stage 5.5 校对（proofread.py）
def _approval_stages(cfg):
    """本次运行的有效审批门集合。

    逻辑在 `utils.approval_policy.approval_stages`（**单一来源**）—— 这里只是把
    cfg 剥出 gates 的薄包装。原先这套判据在 dry-run 预演 / 实际执行 / 启动横幅
    三处各写一份（外加 nfctl 的待审批统计），改一处忘其余就会
    “预演说会停、实跑不停”或“status 里看不到待审批的 stage1”。
    """
    from utils.approval_policy import approval_stages
    return approval_stages((cfg or {}).get("gates"))


def _run_proofread(cfg, progress):
    """阶段5.5：校对（确定性 + 可选 LLM）。返回 (ok, report_path)"""
    try:
        import proofread as pr
        report_path = "data/outline/proofread_report.json"
        ok, msg = pr.run_proofread(
            scope=None,
            report_path=report_path,
            use_llm=bool(cfg.get("gates", {}).get("proofread_llm", False)),
            dry_run=False,
        )
        if ok:
            progress.set_proofread_report(report_path)
        return ok, msg
    except Exception as e:
        return False, str(e)


def run_material_review(progress):
    """stage1 成功后自动生成素材完备度体检报告（失败不阻断，同 vault_links 模式）。

    返回 (thin_names, warn_names)，供 stage2 审批门提醒使用。
    """
    try:
        import material_review as mr
        char_results, world_items, thin_names, warn_names = \
            mr.review("data/setting/setting.json", "data/setting/normalized")
        out = "data/setting/material_review.md"
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        from utils.file_io import write_text
        write_text(out, mr.format_report(char_results, world_items, thin_names, warn_names,
                                         "data/setting/setting.json", "data/setting/normalized"))
        if thin_names:
            print(f"[orchestrator] 素材体检：{len(thin_names)} 个碎片角色"
                  f"（{'、'.join(thin_names)}），报告 → {out}")
        else:
            print(f"[orchestrator] 素材体检：无碎片角色，报告 → {out}")
        return thin_names, warn_names
    except Exception as e:
        print(f"[orchestrator] 素材体检失败（不影响流程）: {e}")
        return [], []


def get_data_root():
    """数据根目录：支持 NOVELFORGE_DATA_DIR 环境变量把 data/ 移到项目外。

    默认返回项目内 data/；设置环境变量后指向外部目录（用户数据与源码分离）。
    """
    env = os.environ.get("NOVELFORGE_DATA_DIR", "").strip()
    if env:
        p = Path(env)
        p.mkdir(parents=True, exist_ok=True)
        return p
    return Path("data")


def load_config():
    """读 (cfg, proj)。**全部走严格 loader**（utils/config_io）。

    2026-10-03：原先三处都是裸 `yaml.safe_load` —— system.yaml / system.local.yaml /
    project.yaml 的重复键会**静默取后值**。止烧阈值（budget.token_limit.*）就在
    system.yaml 里：静默覆盖 = 闸门看着设好了、实际没生效（与 hermes 下 ¥ 记账恒 0
    是同一类"静默失效"）。判定与合并逻辑统一在 config_io.load_pipeline_config。
    """
    return load_pipeline_config()


def _safe_stdout():
    """把 stdout 切到 UTF-8，**让 print 永远不会打死流水线**（实现见 utils/console.py）。

    2026-10-03 实测（本机即复现）：stdout 是**管道**时 Python 用本地编码（cp936），
    而 ¥ / ⚠️ / 💰 / ✅ 这些字符**不在 GBK 里** →
    `UnicodeEncodeError: 'gbk' codec can't encode character '\\xa5'`。
    管道正是 GUI（Electron spawn）与后台任务捕获输出的形态，于是
    `engine: hermes` 下 orchestrator **第一行启动横幅就崩**（实测 dry-run 直接退出码 1）。
    注意：TTY 下 Python 用 UTF-8（PEP 528），所以这个问题只在“被捕获”时才现形 ——
    典型的“本地手跑好好的，GUI 一跑就挂”。

    项目已有同一做法（`nfctl.py` 的 `sys.stdout.reconfigure(encoding="utf-8")`），
    现统一收敛到 `utils.console.ensure_utf8_stdout()`（单一来源）。
    """
    from utils.console import ensure_utf8_stdout
    ensure_utf8_stdout()


def _warn_rewrite_conflict(cfg):
    """auto_rewrite 与 auto_refine 同时开启会改同一批章节 → 启动时明确告警。"""
    gates = cfg.get("gates", {}) or {}
    if gates.get("auto_rewrite") and gates.get("auto_refine"):
        print("[orchestrator] 告警：gates.auto_rewrite 与 gates.auto_refine 同时开启，"
              "两者都会改写同一批章节。")
        print("            以 auto_rewrite 为先；batch_refine 请仅处理审稿报告中的"
              "非 quality 类问题，避免重复改稿。")


def _stop_requested():
    """GUI 是否请求了停止（协作式）。

    延迟导入 nf_api：nf_api 在模块顶层 `from orchestrator import run`，
    顶层反向 import 会成环。CLI 直接跑 orchestrator 时 nf_api 不可导入，
    此处静默降级为“未请求停止”，不影响命令行用法。
    """
    try:
        from nf_api import should_stop
    except Exception:                                       # noqa: BLE001
        return False
    try:
        return bool(should_stop())
    except Exception:                                       # noqa: BLE001
        return False


#: 阶段在 retrying 上被打断时，落终态时写给用户看的原因（单一真源，便于单测）。
RETRY_SETTLE_WHY = {
    "stopped": "已中断（你点了停止）—— 这一阶段没跑完；点运行会从断点继续，已完成的章不受影响",
    "failed": "自动重试已用尽仍失败 —— 看日志里的失败原因",
    "paused": "预算/token 熔断暂停 —— 调大阈值后重跑即可续",
}


def settle_retrying_stage(progress, stage, status):
    """把还挂在 `retrying` 的阶段落成终态。返回是否真的改了。

    为什么必须有这一步（2026-11-03 真机 run 53）：`_finalize` 原来只写 `runs` 表，
    progress 一个字不动 → “自动重试中被打断”的阶段永远停在 `retrying`：
    GUI 上既不是失败也不在跑，重试次数停在 2，用户看到的就是“卡在重试循环里”。
    `retrying` 能进不能出，没有任何出口。

    只动 `retrying`：正在跑（running）/ 已完成（done）的阶段一个字不改 ——
    收尾不该替它们下结论。
    """
    if status not in RETRY_SETTLE_WHY:
        return False
    try:
        st = (progress.data.get("stages") or {}).get(str(stage)) or {}
        if st.get("status") != "retrying":
            return False
        progress.set_stage(stage, status, error=RETRY_SETTLE_WHY[status])
        return True
    except Exception as e:                                  # noqa: BLE001
        print(f"[orchestrator] 警告：收尾写阶段状态失败（{e}）")
        return False


def should_auto_retry(gates, retry_count, truncated, error_text=None):
    """是否该自动重试。返回 (bool, 原因)。判据只有这一份（便于单测）。

    **截断类失败一律不重试**（2026-10-03）：同一个 `max_tokens` 上限再跑一次，
    只会再截断一次 —— 白烧一倍输入（几万~几十万 token）。这类失败要的是
    "调大 `budget.token_limit.per_request_max_tokens` / 改提示词"，不是再赌一次。

    **非可重试错误也不重试**（2026-11-03）：`error_text` 是阶段失败原因
    （`progress.error` / 逐章失败原因，见 `utils/error_contract`）。400/401/403/404、
    模型不可用、请求体被拒 —— 同一输入再跑一次结果完全相同，重试只是白烧时间。
    未传 `error_text` 时保持旧行为（只判截断），调用方不必改造。
    """
    if not (gates or {}).get("auto_retry", True):
        return False, "auto_retry 已关闭"
    if truncated:
        return False, ("上一次失败是**输出被 max_tokens 截断**（finish_reason=length）"
                       "→ 不重试：同一上限只会再截断一次，白烧一倍输入。处理：调大 "
                       "config/system.yaml 的 budget.token_limit.per_request_max_tokens，"
                       "或减小单次任务量 / 改提示词")
    if error_text:
        from utils import error_contract
        _ok, _why = error_contract.retryable(str(error_text))
        if not _ok and _why:
            return False, _why
    if retry_count >= int((gates or {}).get("auto_retry_max_rounds", 2)):
        return False, "已达重试轮次上限"
    return True, ""


def artifact_gate(stage, progress, root="."):
    """完成判定挂产物（2026-10-11 欠账甲2）：空/缺失产物不判"完成"。

    返回 None = 放行；否则返回错误串，并已把该阶段标 failed。设计约束：
    · **只判已被标完成的阶段** —— 完成判定推翻的只能是"完成标记"本身；
      测试注入的替身 stage（FakeStage）不碰 progress、不标 done，闸门不越权
      替它们定失败（2026-10-11 实测：无差别开火把两族既有测试的期望 rc 0/2
      全打成 1 —— 语义收窄后既守住验收线，又不误伤）；
    · 绝不静默放行 —— 0 行产物此前能一路走完审批门（exists() 只看有没有）；
    · 绝不替用户跳过 —— 继续只有两条路：重跑本阶段，或 /stage/skip 显式带理由跳过；
    · 不触发 auto_retry（产物判定是结论不是偶发，同输入重跑同样结果，重试即白烧）。
    抽成独立函数：run() 整跑代价太大，nfctl 测试要能直接打这个分支。
    """
    if progress.stage_status(stage) != "done":
        return None
    missing = missing_artifacts(stage, root)
    if not missing:
        return None
    err = ("产物校验未过：" + "、".join(missing)
           + " —— 空产物不判完成；重跑本阶段，或用跳过（显式带理由）放行后续")
    progress.set_stage(stage, "failed", error=err)
    return err


def run(from_stage=1, only_stage=None, client=None, verbose=False, dry_run=False,
        stages=None, chapters=None, cleanup_stage1=False):
    """跑流水线。

    `stages` = 自由模式（`--stages 3,5,7`）的显式阶段集合：只改“执行哪些阶段”
    这一个来源，已完成跳过 / 审批门 / 断点续跑 / 预算熔断 / 规划四态一律走原路径。
    与 `only_stage`（单跑）互斥，由 CLI 层先拦（`utils.stage_select`）。

    `chapters` = 阶段 4 的章范围（set，如 {1,2,3}）。只缩"这一轮写哪些章"，
    不改断点续跑/失败/半成品任何一条判据 —— 不可用清单第 1 条“没法定跑到哪为止”。

    `cleanup_stage1` = 阶段 1 的“重新归并清理”（P2 加固）：强制全量、本轮不把
    canon 放进提示词；仅由素材页按钮传 True，其余阶段忽略。
    """
    _safe_stdout()      # 管道 stdout 下 ¥/emoji 会把启动横幅直接搞崩（见其 docstring）
    cfg, proj = load_config()
    _warn_rewrite_conflict(cfg)
    _tl = (cfg.get("budget", {}) or {}).get("token_limit") or {}
    _engine = resolve_engine(cfg)
    if _engine == "hermes":
        # 刻意不用 U+00A5 的 ¥：它不在 GBK 里（管道 stdout 下必崩）。￥（全角）安全。
        print("[orchestrator] engine=hermes：LLM 走 agent 子会话（订阅流量，model.* 不适用）；"
              "cost 记 0 + 真实 token 留痕 → **￥ 预算熔断对本引擎不生效（刻意语义）**，"
              "止烧靠 token 级熔断")
    elif _engine == "dsh":
        # 2026-11-17：DSH 与 hermes 同口径（订阅执行、金额恒 0、token 照记）。
        # 2026-11-20 作者定案：只调用 DSH，执行档用 desktop（不碰 headless）。
        # 台词必须说清“模型由 DSH 决定”，否则用户会以为改 model.* 能换模型。
        print("[orchestrator] engine=dsh：LLM 走 DeepSeek Harness（执行档 "
              + str((cfg.get("dsh") or {}).get("profile") or "desktop")
              + "，model.* 不适用，模型由 DSH 决定）；cost 记 0 + 真实 token 留痕 "
              "→ **￥ 预算熔断对本引擎不生效（刻意语义）**，止烧靠 token 级熔断")
    elif _engine == "self":
        # engine: self —— 程序**不调用任何模型**，只把每阶段写成任务书交外部执行；
        # 下次运行时按盘上产物续跑（产物齐 = 阶段完成）。台词必须说清这一点，
        # 否则用户会以为"跑了但什么都没发生"。
        print("[orchestrator] engine=self：本引擎**不调用任何模型**。"
              "每阶段产出任务书（data/state/tasks/self/stageN/）→ 你执行完把产物"
              "写到**候选区**（data/_pending/stageN/）→ 作者批准后程序合成到正式路径"
              "→ 再跑一次续跑（零 token）")
    if _tl.get("enabled"):
        print(f"[orchestrator] token 级熔断：单章预算="
              f"{_tl.get('chapter_max_tokens') or '不限'}"
              f"｜单请求输出={_tl.get('per_request_max_tokens') or '不限'}（只观测）"
              f"｜本 run 累计上限={_tl.get('max_total_tokens') or '不限'} token")
    else:
        # ⚠️ 本行**不要**出现 U+00A5 的 ¥ / emoji：它们不在 GBK 里，而这一行在
        # “被捕获的 stdout”（GUI/后台任务）下是 cp936 → 一行日志就能把启动搞崩
        # （本轮实测踩到：engine=direct + 无 token_limit 时启动即 UnicodeEncodeError）。
        # _safe_stdout() 已兜一道，这里再保证字符本身安全（双保险）。
        print("[orchestrator] 注意：token 级熔断未开启（budget.token_limit.enabled=false）"
              "：engine=" + str(_engine) + " 下若金额也不计费（hermes），"
              "则**本轮没有任何止烧闸门**")
    # 误开 auto_rewrite 会在审稿前先跑一轮重写（同一批章节改两遍 = 双倍烧），
    # 启动时把生效值打出来，别让人靠翻 YAML 猜。
    print(f"[orchestrator] gates: auto_rewrite={bool(cfg.get('gates', {}).get('auto_rewrite'))}"
          f" auto_refine={bool(cfg.get('gates', {}).get('auto_refine'))}"
          f" review_after_stage4={bool(cfg.get('gates', {}).get('review_after_stage4'))}"
          f" material_autonomy={bool(cfg.get('gates', {}).get('material_autonomy'))}")
    if verbose:
        os.environ["NOVELFORGE_DEBUG"] = "1"
        print("[orchestrator] verbose：将把每次 LLM 请求/响应原文落盘 data/state/llm_raw/")
        print(f"[orchestrator] verbose：engine={cfg.get('engine')} 预算={cfg.get('budget', {}).get('limit_yuan')}"
              f" 审批门={_approval_stages(cfg)}")
        for k, v in (cfg.get("model") or {}).items():
            print(f"[orchestrator] verbose：model.{k} = {v.get('provider', '?')}/{v.get('id', '?')}")
    progress = ProgressManager("data/state/progress.json")
    # 多书隔离（P0.7 #10）：progress 记录的书名与 project.yaml 不一致时提示
    prev_book = progress.data.get("project", "")
    book_name = proj.get("book", {}).get("name", "")
    if prev_book and prev_book != book_name:
        print(f"[orchestrator] 注意：progress 记录的书名“{prev_book}”"
              f"与 project.yaml“{book_name}”不一致")
        print("             换书请用: python scripts/switch_book.py --archive "
              f"(归档“{prev_book}”) / --restore \"书名\"；继续将按 project.yaml 处理")
    progress.data["project"] = book_name
    # ---- 自由模式：本次要按序执行哪些阶段（唯一来源）----
    # 报缺**只在多选模式**启用：--from / --stage 是续跑、重跑语义，历史上游
    # 可能就是还没跑，给它们加拦会打破既有流程与测试（见 utils/stage_select）。
    order = stage_order(stages=stages, only_stage=only_stage, from_stage=from_stage)
    if stages:
        # 已完成的阶段本次会被跳过，不为它验料（否则"上游产物被清过但该件已完成"
        # 会被误拦，而它根本不会跑）
        todo = [n for n in order
                if not (only_stage is None and progress.stage_status(n) == "done")]
        problems = preflight_lines(todo, ".", will_produce=todo)
        if problems:
            print("[orchestrator] 无法执行：所选工序缺上游产物"
                  "（执行前统一拦截，一次报全，不跑一半才报）")
            for _ln in problems:
                print("  · " + _ln)
            print("[orchestrator] 处理：按上面“建议”先跑缺的那件再重来；"
                  "确实不想跑就对它用“跳过（带理由）”。"
                  "各阶段状态: python scripts/nfctl.py status")
            return 1
        print(f"[orchestrator] 自由模式：所选 {order}，"
              f"本次将执行 {todo if todo else '（所选均已完成，无事可做）'}")
    db = RunDB("logs/runs.db")
    run_id = None
    finished = False   # 正常路径已显式收尾置 True；兜底据此判断是否需补偿
    # 跨进程运行锁（2026-10-17 第14次试跑修复）：对象先建、锁在 try 内拿，
    # finally 统一释放 —— 保证任何退出路径都不残留本进程持有的锁。
    from utils.run_lock import RunLock
    run_lock = RunLock("data/state/run.lock")

    # 当前阶段号（供 _finalize 收尾时把还挂在 retrying 的阶段落成终态）。
    # 不用闭包直接读 `n`：_finalize 在循环外也可能被调用（预算/锁分支），
    # 那时 `n` 还没绑定，会抛 NameError 把收尾本身搞崩。
    _cur_stage = {"n": None}

    def _finalize(status, code):
        """收尾：写 runs 状态 + 把阶段落成终态 + 标记已完成，返回退出码（幂等）。

        2026-11-03 补后半句。此前只写 `runs` 表，**progress.json 一个字不动** ——
        于是“重试中被打断”的路径把阶段永远留在 `status: retrying`：
        GUI 上既不是失败也不在跑，重试次数还停在 2，用户看到的就是
        “卡在重试循环里”（真机 run 53 实测：runs=stopped，stage4 至今还是 retrying）。
        卡住的阶段没有任何出口 —— `retrying` 能进不能出。
        """
        nonlocal finished
        # 收尾撤掉运行标记：不撤的话，下一轮/下次启动会把"上一轮的 pid"当成失联。
        liveness.clear_run_marker(progress)
        _n = _cur_stage.get("n")
        if _n is not None:
            settle_retrying_stage(progress, _n, status)
        try:
            db.finish_run(run_id, status)
        except Exception as e:                              # noqa: BLE001
            print(f"[orchestrator] 警告：写 runs 状态失败（{e}），交由 finally 兜底")
        # 本书成本账（2026-11-05）：机器侧读数自动刷新；Agent 侧花费由执行方
        # 用 `python scripts/book_cost.py record --yuan N` 补 —— 读不到就不猜。
        try:
            book_cost.auto_record(Path.cwd(), db=db)
        except Exception as e:                              # noqa: BLE001
            print(f"[orchestrator] 警告：本书成本账写入失败（{e}）")
        finished = True
        return code

    try:
        budget = cfg.get("budget", {})
        limit_yuan = float(os.environ.get("BUDGET_LIMIT_YUAN") or budget.get("limit_yuan", 300))
        cost = CostTracker(db, limit_yuan=limit_yuan,
                           warn_ratio=budget.get("warn_ratio", 0.7),
                           # token 级熔断（P0 止烧）：hermes 下 ¥ 恒 0 → 真正的闸门在这里。
                           # 判据仍在 CostTracker.status()（单一来源），此处只做接线。
                           token_limit=budget.get("token_limit"))

        if dry_run:
            # 预演模式：只打印执行计划，不调 LLM、不写产物、不建 runs 记录。
            # 判定逻辑与实跑完全一致（断点/审批门/预算），保证“预演=实跑会走到的路径”。
            print("[orchestrator] === dry-run 预演开始 ===")
            planned = []
            for n in order:
                if progress.stage_status(n) == "done" and not only_stage:
                    print(f"[dry-run] 阶段{n} 已完成，将跳过")
                    continue
                req = _approval_stages(cfg)
                pending = [s for s in req
                           if n > s and progress.stage_status(s) == "done"
                           and not progress.is_approved(s)]
                if pending:
                    print(f"[dry-run] 阶段{n} 前会停在审批门：{pending}（需先 approve.py --stage "
                          f"{' '.join(map(str, pending))}）")
                    break
                planned.append(n)
                print(f"[dry-run] 阶段{n} 将执行")
            print(f"[dry-run] 计划执行 {len(planned)} 个阶段：{planned or '（无，全部跳过或被审批门拦住）'}")
            print("[dry-run] 预计费用请用 estimate_tokens.py 查看（按历史均值/字符折算）")
            print("[orchestrator] === dry-run 预演结束（未产生任何实际调用/写入）===")
            return 0

        # 跨进程互斥（2026-10-17）：nf_api 的 409 只防**同进程**双跑；CLI
        # orchestrator 与 GUI 后台任务可以同时起两条流水线，互踩 progress.json /
        # runs.db / data/chapters。拿不到锁 = 已有一条活着的流水线，直接退出。
        lock_ok, lock_msg = run_lock.acquire()
        if not lock_ok:
            print("[orchestrator] 无法获取运行锁：" + lock_msg)
            return 1
        # 锁到手后再清扫：库里的 status=running 必是历史遗留（活的那条已被锁挡住）。
        swept = db.sweep_stale_running()
        if swept:
            print(f"[orchestrator] 启动清扫：{swept} 条历史遗留的 running 脏行"
                  "已标记为 interrupted（强杀/崩溃留下的，不是活任务）")

        run_id = db.start_run(
            # NF_RUN_PLAN：调用方（单章重跑）要说明"这是一次 rerun"，而不是
            # 一条与整本 run 无法区分的 stages=[4, 5, 6] 记录。
            plan_json=(os.environ.get("NF_RUN_PLAN") or
                       (f"stages={stages}" if stages
                        else f"from={from_stage} only={only_stage}")))
        # 运行态真相（F02，2026-11-03）：把本进程 pid 写进 progress。读取端
        # （/state、GUI）据此判断"running 是真的在跑，还是崩溃留下的"。
        liveness.mark_run_start(progress, stage=(only_stage or from_stage))

        def _post_stage(n):
            """阶段成功后的后置动作（快照 / 素材体检 / 自动重写 / 审稿门 / 校对）。

            返回退出码：3 = 停下等人工审阅；非 3 非零 = 后置检查失败（审稿门
            fail-closed，P0-2）；None = 继续往下跑。

            ## 为什么抽成函数（2026-10-01）

            原先这整块写在“首次就成功”的 `if ok:` 分支里，于是
            **“首次失败 → 自动重试成功”**的路径会**整块跳过**它 —— 最严重的是
            `review_after_stage4`：本应在 stage4 跑完后停下等人工审稿，被跳过后
            流水线直接冲进 stage5/6，用户根本没机会看那几十章的审查结果。
            而 `auto_retry` 默认开，首次失败是常见路径，不是边角情况。
            """
            # 单章重写（GUI“重写本章”/ Agent 的 nf_rewrite_chapter）只写稿，
            # 不跑后置审稿/自动重写：那些是“跑完整个阶段”的动作，会把一次
            # 十几分钟的重写拖成半小时以上，而且用户没要求。
            if os.environ.get("NF_SKIP_POST_STAGE") == "1":
                print("[orchestrator] NF_SKIP_POST_STAGE=1：跳过阶段后置钩子"
                      "（单章重写只写稿；审稿请单独跑阶段 5）")
                return None
            # 重跑成功 → 清除打回标记
            st_now = progress.data["stages"].get(str(n), {})
            if st_now.pop("rejected", None) is not None:
                progress.save()
            try:
                snap.snapshot(f"stage{n}_done")  # 阶段成功 → 快照
            except Exception as e:
                print(f"[orchestrator] 快照失败（不影响流程）: {e}")

            # stage5 改稿裁定闸（2026-11-04 N1=B）：模型改稿已生成裁定项，
            # 但还没被作者逐条勾选 —— 停下来等，不标 done、不进 stage6。
            if n == 5 and progress.stage_status(5) == "awaiting_review":
                _pend = (progress.data.get("stages", {}).get("5", {}) or {}).get("pending") or []
                print("[orchestrator] stage5 改稿待裁定：第 %s 章 —— 在“审稿”页逐条勾选并合成后重跑即续上"
                      % "、".join(str(x) for x in _pend[:10]))
                db.finish_run(run_id, "waiting_review")
                return 3
            # 设定基线（P1-5，2026-11-19）：阶段 5 收尾记一次“这些章是按哪版设定检查的”。
            # 只记不判，也不调模型；以后设定条目改了，`GET /setting/impact` 会算出
            # 哪些已检查的章要复检。放在 awaiting_review 之后：还没合成时记了不准。
            if n == 5:
                try:
                    from utils import setting_impact as _si
                    _r = _si.record()
                    if _r.get("recorded"):
                        print("[orchestrator] 设定基线：记下 %d 章（设定再改时会算出哪些章要复检）"
                              % _r["recorded"])
                    elif _r.get("reason"):
                        print("[orchestrator] 设定基线未记：%s" % _r["reason"])
                except Exception as e:                          # noqa: BLE001
                    print(f"[orchestrator] 设定基线记录失败（不影响检查）: "
                          f"{type(e).__name__}: {e}")
            # ④ 语义审稿（2026-11-03，窄口）：**默认关**（gates.semantic_review=false）。
            # 打开后，阶段 4 跑完会给"不合格 / 待重写"的章各开一个审稿讨论 + 任务书
            # （零 token，不调模型），然后停在等人工 —— 因为要不要改、怎么改是作者的事。
            if n == 4 and (cfg.get("gates", {}) or {}).get("semantic_review", False):
                try:
                    from utils import review_semantic
                    _st4 = (progress.data.get("stages", {}) or {}).get("4", {}) or {}
                    _ns = sorted({int(x) for x in list(_st4.get("invalid") or [])
                                  + [int(x) for x in (_st4.get("needs_rewrite") or [])]})
                    _built = []
                    for _n in _ns:
                        _r = review_semantic.build_review(_n, root=".")
                        if _r.get("ok"):
                            _built.append(_n)
                        else:
                            print("[orchestrator] 语义审稿跳过第%d章：%s"
                                  % (_n, _r.get("error")))
                    if _built:
                        print("[orchestrator] 语义审稿：已为第 %s 章开讨论、出任务书"
                              "（零 token）—— 看完再决定改不改" % _built)
                        return 3
                except Exception as _e:                      # noqa: BLE001
                    print(f"[orchestrator] 语义审稿接线异常（不影响主流程）: "
                          f"{type(_e).__name__}: {_e}")
            if n == 1:
                # P1.5：stage1 归并完成后自动生成素材体检报告（不阻断）
                run_material_review(progress)
                # P1.5-3：auto-thin 闭环（**默认关**）。
                # 会自动改设定集，故必须用户显式开启；
                # 失败不阻断 —— stage2 审批门仍有提醒兜底。
                if (cfg.get("gates", {}) or {}).get("setting_refine_auto", False):
                    try:
                        import setting_refine as srfy
                        max_rounds = int((cfg.get("gates", {}) or {}).get(
                            "setting_refine_max_rounds",
                            srfy.DEFAULT_MAX_ROUNDS))
                        ok_sr, msg_sr, _st = srfy.run_auto_thin(
                            cfg, proj, client=client,
                            task_dir="data/state/tasks",
                            max_rounds=max_rounds)
                        print(f"[orchestrator] 设定补全(auto-thin) 结果: {msg_sr}")
                    except Exception as e:
                        print(f"[orchestrator] 设定补全(auto-thin) 失败（不影响流程）: {e}")
            if n == 4 and (cfg.get("gates", {}) or {}).get("auto_rewrite", False):
                # 方向3 质量自评闭环：重写 quality<阈值 的章节
                # 必须排在 review_after_stage4 审稿分支之前（F5），
                # 使审查看到的已是重写后的章节。失败不阻断流程。
                try:
                    import auto_rewrite as ar
                    ok_ar, msg_ar, _stats = ar.run_auto_rewrite(
                        cfg, proj, progress, db=db, cost=cost, run_id=run_id,
                        client=client, task_dir="data/state/tasks")
                    print(f"[orchestrator] 自动重写结果: {msg_ar}")
                except Exception as e:
                    print(f"[orchestrator] 自动重写失败（不影响流程）: {e}")
            if n == 4 and cfg.get("gates", {}).get("review_after_stage4", False):
                # P0 审稿→修稿闭环：stage4 完成后自动调用审查
                try:
                    import chapter_review as cr
                    print("[orchestrator] stage4 完成，启动章节审查...")
                    ok_rev, msg_rev = cr.run_review(
                        scope=None,
                        report_path="data/outline/review_report.json",
                        dry_run=False,
                        client=client,
                    )
                    print(f"[orchestrator] 审查结果: {msg_rev}")
                    if ok_rev:
                        progress.set_review_report("data/outline/review_report.json")
                        print("[orchestrator] 请审阅 data/outline/review_report.md，"
                              "然后运行: python scripts/batch_refine.py")
                        db.finish_run(run_id, "waiting_review")
                        return 3  # 复用 waiting_approval 语义（等待用户审阅）
                    # P0-2 fail-closed（2026-10-01）：审查跑挂 / JSON 解析失败 = 审稿门
                    # 失守。旧逻辑静默 return None → 流水线直接冲进 stage5，用户根本
                    # 不知道审查没发生。门必须挡住，失败原因必须给人看。
                    print("[orchestrator] 审查失败 —— 审稿门 fail-closed：暂停流水线"
                          "（先修 chapter_review 输出可解析性，再重跑收尾）")
                    return 1
                except Exception as e:
                    # P0-2 fail-closed：异常同样不许静默跳过审稿门
                    print(f"[orchestrator] 审查异常 —— 审稿门 fail-closed，暂停流水线: {e}")
                    return 1
            # stage 5.5：校对（润色后、Word 前）
            if n == 5 and cfg.get("gates", {}).get("proofread_after_polish", False):
                try:
                    print("[orchestrator] stage5 完成，启动校对...")
                    ok_pr, msg_pr = _run_proofread(cfg, progress)
                    print(f"[orchestrator] 校对结果: {msg_pr}")
                    if ok_pr:
                        print("[orchestrator] 请审阅 data/outline/proofread_report.md")
                except Exception as e:
                    print(f"[orchestrator] 校对失败（不影响流程）: {e}")
            return None

        # order 已在进入 try 之前按 --stages / --stage / --from 三选一算好
        # （utils.stage_select.stage_order）—— 这里不再重算：两处各算一次，
        # 自由模式的集合就会在这行被打回 range()，静默跑错范围。

        def _budget_gate(where=""):
            """阶段边界 / 重试前后的**统一**熔断闸门。返回退出码 2 或 None。

            判据只有一份（`CostTracker.status_detail`）：金额（direct 按量计费）与
            token（engine: hermes 走订阅流量、¥ 记账恒 0 → 真正的闸门是 token）。
            熔断必须**说清是哪条判据命中 + 该调哪个键** —— 否则用户面对
            “预算超限（已用 0.00 元）”只能瞎猜（hermes 下旧日志就是这个形状）。
            """
            detail = cost.status_detail(run_id)
            if detail["state"] != "pause":
                return None
            print(f"[orchestrator] 熔断暂停[{detail['reason']}]{where}：{detail['message']}"
                  f"（累计 token={detail['tokens']}，已用 {detail['spent_yuan']:.2f} 元）")
            _tip = {
                "tokens_total": "调大 budget.token_limit.max_total_tokens",
                "tokens_chapter": "调大 budget.token_limit.chapter_max_tokens",
                "yuan": "调大 budget.limit_yuan",
            }.get(detail["reason"], "调大对应的 budget.token_limit 阈值")
            print("[orchestrator]   处理：" + _tip
                  + " → 界面点“恢复并继续”（或清 data/state/progress.json 的 budget.paused）"
                  " → python scripts/orchestrator.py --from N 续跑（已完成阶段不重跑）")
            _b = progress.data.setdefault("budget", {})
            _b["paused"] = True
            _b["paused_reason"] = detail["reason"]
            _b["paused_message"] = detail["message"]
            progress.save()
            return 2

        def _self_stage(n):
            """engine: self 推进一步。返回 None = 本阶段已放行、继续下一阶段；否则返回退出码（已收尾）。

            ## 判据只有一条：盘上的产物

            不读"执行方说完成了"，也不看 token/耗时（self 下没有模型可记账）。
            各阶段用**自己的** `self_done` 判"齐全"（例如阶段 4 要看每章是否合格，
            而不是 raw 目录非空 —— 后者写一章就算"完成"，是真会漏掉几十章的坑）。

            ## 顺序为什么是"先判完成、再出任务书"

            产物齐 → 先做确定性收尾（补摘要/合并报告），再标 done 并继续；
            产物缺 → 出任务书、标 `awaiting_external`、退出码 3（与审批门同码，
            但 progress 里能看到 `awaiting_external`，nf_api/界面据此给不同台词）。
            """
            stg = STAGES[n]
            extra = {"chapters": chapters} if (n == 4 and chapters) else {}

            def _settle():
                fn = getattr(stg, "settle_self", None)
                if not fn:
                    return
                try:
                    fn(cfg, proj, progress, **extra)
                except Exception as e:                      # noqa: BLE001
                    print(f"[orchestrator] 阶段{n} 收尾失败（不影响完成判定）: "
                          f"{type(e).__name__}: {e}")

            def _side_reports():
                """零 token 的确定性附属报告 —— self 下也要出（2026-11-04）。

                `_post_stage(1)` 会在阶段 1 成功后生成素材体检报告，但那条路只走
                真跑分支；`engine: self` 是**独立分支**，判完完成就 return，
                于是这份报告在 self 下**永远不生成**，而界面上“素材体检”那一行
                一直挂着（作者第 13 条“打不开素材体检报告，文件不存在”的真根因之一）。

                判据：**需不需要模型**。素材体检是纯确定性统计（读 setting.json +
                normalized/），零 token，与引擎无关，必须出；而
                auto_rewrite / review_after_stage4 / 校对这些要模型，self 下照旧不跑
                （否则“self 零 token”这条承诺就破了）。
                """
                if n == 1:
                    try:
                        run_material_review(progress)
                    except Exception as e:                  # noqa: BLE001
                        print(f"[orchestrator] 素材体检报告生成失败（不影响流程）: "
                              f"{type(e).__name__}: {e}")

            done_fn = getattr(stg, "self_done", None)
            if done_fn:
                _ok, _why = done_fn(cfg, proj, progress, **extra)
            else:
                _miss = missing_artifacts(n, ".")
                _ok = not _miss
                _why = ("缺产物：" + "、".join(_miss)) if _miss else "产物齐备"
            if _ok:
                _settle()
                _side_reports()
                progress.mark_stage_done(n)
                if n in _approval_stages(cfg):
                    progress.set_approved(n, False)
                print(f"[orchestrator] 阶段{n} 产物齐全（{_why}）→ 判完成，继续"
                      + ("（本阶段有审批门，下一步会停下等你确认）"
                         if n in _approval_stages(cfg) else ""))
                return None

            # 候选已就位、只差作者批准 → **不重出任务书**，把"在等谁"说清楚。
            # 2026-11-11（产物闸）：产物不再直接写正式路径，先写候选区、作者批准才合成。
            # 这一段是那个语义在流程里的落点 —— 少了它，作者会看到"任务书已生成"，
            # 以为执行方没干活，实际是自己在等自己。
            _pend = None
            try:
                from utils import product_gate as _pg
                _rels = []
                for _st in sorted(_pg.REGISTERED_STAGES):
                    if int(_st) == int(n):
                        _rels = _pg.product_rels(".", _st)
                for _rel in _rels:
                    _stt = _pg.status(".", n, _rel)
                    if _stt.get("state") in ("pending", "stale"):
                        _pend = _stt
                        break
            except Exception:                               # noqa: BLE001
                _pend = None
            if _pend:
                progress.set_stage(n, "awaiting_external", awaiting="author_review",
                                   candidate=_pend.get("pending") or "",
                                   task_hint=_pend.get("why") or "")
                print(f"[orchestrator] 阶段{n} 候选已就位，**等作者批准**："
                      f"{_pend.get('pending')}")
                print(f"[orchestrator] {_pend.get('why')}")
                print("[orchestrator] 批准之后重跑本命令，程序会把批准过的那一版合成到正式路径。")
                return _finalize("waiting_external", 3)

            try:
                res = stg.emit_tasks(cfg, proj, progress, task_dir="data/state/tasks/self",
                                     **extra)
            except Exception as e:                          # noqa: BLE001
                # 任务书构造失败（最常见的成因是"输入文件段格式不认"或材料读不出来）。
                # 以前这里会直接把异常抛穿整个 run —— 界面只看到"崩了"，不知道卡在哪。
                err = "阶段%d 任务书生成失败：%s: %s" % (n, type(e).__name__, str(e)[:300])
                progress.set_stage(n, "failed", error=err)
                print("[orchestrator] " + err)
                return _finalize("failed", 1)
            if res.get("done"):
                # 例如阶段 1 的"素材无变化，复用设定集"：没有任务要做。
                _settle()
                _side_reports()
                progress.mark_stage_done(n)
                if n in _approval_stages(cfg):
                    progress.set_approved(n, False)
                print(f"[orchestrator] 阶段{n} 无需外部执行：{res.get('hint') or _why}")
                return None
            if res.get("blocked"):
                err = res["blocked"]
                progress.set_stage(n, "failed", error=err)
                print(f"[orchestrator] 阶段{n} 无法生成任务书：{err}")
                return _finalize("failed", 1)

            tasks = res.get("tasks") or []
            paths = [t.get("path") for t in tasks]
            progress.set_stage(n, "awaiting_external",
                               tasks=paths, task_hint=res.get("hint") or "")
            print(f"\n[orchestrator] 阶段{n} 任务书已生成：{len(tasks)} 份"
                  f"（engine=self：程序到此为止，**不调用模型**）")
            for t in tasks:
                tg = t.get("target")
                tg_s = "、".join(tg) if isinstance(tg, list) else tg
                _extra = ""
                if t.get("inlined"):
                    _extra = "（已内联 %d 个输入文件，无需自己去读）" % t["inlined"]
                if t.get("missing"):
                    _extra += "（**缺 %d 个输入**：%s）" % (len(t["missing"]),
                                                         "、".join(str(x) for x in t["missing"][:3]))
                print(f"  · {t.get('path')}  →  产物 {tg_s}{_extra}")
            if res.get("hint"):
                print(f"[orchestrator] {res['hint']}")
            print(f"[orchestrator] 执行完把产物写到上面这些路径（候选区），然后重跑："
                  f"python scripts/orchestrator.py"
                  f"{'' if only_stage is None else ' --stage %d' % n}"
                  f"（self 模式下重跑零 token；**候选要经作者批准，程序才会合成到正式路径**）")
            return _finalize("waiting_external", 3)

        for _idx, n in enumerate(order):
            _cur_stage["n"] = n
            # 上游未放行就不许进下游（2026-11-04，单章重跑暴露的缺口）：
            # 正常流程靠 `_post_stage` 的审批/裁定门停下；但单章重跑设了
            # NF_SKIP_POST_STAGE（不跑整本审稿/自动重写），stage5 的
            # “改稿待裁定 / 按范围完成”会被直接跨过去 —— 下游拿不到 checked
            # 就以“无 checked 章节”失败，把一个正常的人工门伪装成故障。
            # 判据只看**本次 order 里紧邻的上一个阶段**的落盘状态。
            if _idx > 0:
                _prev = order[_idx - 1]
                _pst = (progress.data.get("stages", {}) or {}).get(str(_prev), {}) or {}
                _pstat = _pst.get("status")
                if _pstat in ("awaiting_review", "awaiting_external", "partial"):
                    print(f"[orchestrator] 阶段{_prev} 尚未放行（{_pstat}）"
                          f"—— 不再进入阶段{n}")
                    return _finalize("waiting_review", 3)
                if _pstat == "failed":
                    print(f"[orchestrator] 阶段{_prev} 失败 —— 不再进入阶段{n}")
                    return _finalize("failed", 1)
            # 用户中断（GUI“停止”）：每轮阶段开始前检查，置位则不再启动新阶段。
            # 已经跑完的阶段照常保留（断点续跑语义不变）。
            if _stop_requested():
                print("[orchestrator] 收到停止请求，中断")
                return _finalize("stopped", 4)  # 退出码 4：用户中断
            # 预算熔断
            _code = _budget_gate(f"（阶段{n} 启动前）")
            if _code is not None:
                return _finalize("paused", _code)
            # 打回提示：该阶段曾被打回（reject.py），重跑前告知原因
            st_n = progress.data["stages"].get(str(n), {})
            if st_n.get("rejected"):
                print(f"[orchestrator] 阶段{n} 曾被打回"
                      f"（{st_n.get('rejected_at', '')}）：{st_n['rejected']}，正在重跑")
            # 审批门：已完成但未人工确认的阶段 → 暂停（判据在 _approval_stages，单一来源）
            req = _approval_stages(cfg)
            pending_approvals = [s for s in req
                                 if n > s and progress.stage_status(s) == "done"
                                 and not progress.is_approved(s)]
            if pending_approvals:
                for s in pending_approvals:
                    if s == 1:
                        print("[orchestrator] 阶段1（素材归并）未获人工确认，暂停 —— "
                              "**陪跑模式**（gates.material_autonomy=false）。")
                        print("[orchestrator]   下一步：① 看冲突清单 "
                              "`GET /setting/conflicts`（或 GUI 素材面板）；"
                              "② 拍板 `nf_set_material_status` 或 "
                              "`material_review.py --reject \"名字\" --reason \"…\"`；"
                              "③ 确认 `approve.py --stage 1`。"
                              "想让它自动继续，把 gates.material_autonomy 设为 true。")
                    elif s == 2:
                        print("[orchestrator] 阶段2 未获人工确认，暂停。"
                              "请审阅 data/outline/global.md 后在主会话确认"
                              "（approve.py --stage 2）")
                    elif s == 6:
                        print("[orchestrator] 阶段6（润色）未获人工确认，暂停。"
                              "请审阅 data/chapters/refined/ 后在主会话确认"
                              "（approve.py --stage 6）；不满意可用"
                              "reject.py --stage 6 \"意见\" 打回重跑")
                    else:
                        print(f"[orchestrator] 阶段{s} 未获人工确认，暂停。"
                              f"（approve.py --stage {s}）")
                # P1.5：审批前若设定集有碎片角色，提醒先补全（可配开关关闭）
                if 2 in pending_approvals and cfg.get("gates", {}).get(
                        "setting_refine_reminder", True):
                    try:
                        import material_review as mr
                        _, _, thin_names, _ = mr.review("data/setting/setting.json",
                                                        "data/setting/normalized")
                        if thin_names:
                            print("[orchestrator] 提醒：设定集存在碎片角色"
                                  f"（{'、'.join(thin_names)}）。"
                                  "建议先审 data/setting/material_review.md，"
                                  "并跑 python scripts/setting_refine.py 补全后再审批。")
                    except Exception as e:
                        print(f"[orchestrator] 补全提醒检查失败（不影响流程）: {e}")
                return _finalize("waiting_approval", 3)
            # 断点：已完成阶段跳过
            if progress.stage_status(n) == "done" and not only_stage:
                print(f"[orchestrator] 阶段{n} 已完成，跳过")
                continue
            # ---- engine: self：不调模型。产物齐 → 判完成并继续；不齐 → 出任务书后停 ----
            # 只有 1~6 有 emit_tasks（阶段 7/8 本来就是本地导出，照常走 run_stage）。
            if _engine == "self" and hasattr(STAGES[n], "emit_tasks"):
                _code = _self_stage(n)
                if _code is not None:
                    return _code
                continue
            print(f"\n[orchestrator] ==== 开始阶段 {n} ====")
            # 安全护栏：阶段执行前快照，执行中崩掉可恢复
            if not only_stage:
                try:
                    snap.snapshot(f"before_stage{n}")
                    print(f"[orchestrator] 阶段{n} 前快照已保存")
                except Exception as e:
                    print(f"[orchestrator] 阶段前快照失败（不影响流程）: {e}")
            # 记录阶段开始时刻：自动重试前用它判定"这次失败之后有没有新的截断标记"
            _stage_started_iso = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
            # 章范围（2026-11-02，清单第 1 条）对阶段 4/5/6 有意义（2026-11-04 扩到 5/6：
            # 单章重跑只重做这一章的检查与润色，不许整本重算）；其余阶段签名
            # 一致，多传会 TypeError，所以按阶段给。
            # ⚠️ 这个 dict 必须在**首次调用与自动重试**两处一起用（2026-11-03 修）：
            # 重试那行原先漏了它，于是"只写 1-3"的 run 一进重试就退化成整本跑 ——
            # 真机实测：限定 1-3 的 run 写完了 1-3 之后又去写第 4、5 章。
            _extra = {"chapters": chapters} if (n in (4, 5, 6) and chapters) else {}
            if n == 1 and cleanup_stage1:
                _extra["cleanup"] = True
            ok, msg = STAGES[n].run_stage(cfg, proj, progress, db, cost, client=client,
                                          task_dir="data/state/tasks", run_id=run_id,
                                          **_extra)
            print(f"[orchestrator] 阶段{n} 结果: {msg}")
            # 按范围完成 = 部分完成（2026-11-03，作者拍板）：既不是失败（不重试、
            # 不标 failed、不铺废稿），也不是完成（不进下游阶段）。停在"等你确认"上。
            # 判据只看 stage4 落在 progress 的状态 —— 它已经把"范围里齐、范围外缺"
            # 算清楚了，orchestrator 不重复算一遍。
            if progress.stage_status(n) == "partial":
                _st = (progress.data.get("stages", {}) or {}).get(str(n)) or {}
                _left = _st.get("chapters_left") or []
                print(f"[orchestrator] 阶段{n} **按范围完成**（部分）：还有第 "
                      f"{_left} 章没写 —— 本轮到此为止（不重试、不进下游）；"
                      "把剩下的章号填进范围再跑即可续写")
                return _finalize("waiting_review", 3)
            # P0-4：阶段内请求的停止（stage4 章间检查等）立即收尾 —— 不再等下一个
            # 阶段边界，也绝不带着停止继续跑后置钩子（审稿等 LLM 动作）。
            if _stop_requested():
                print("[orchestrator] 阶段后收到停止请求，中断")
                return _finalize("stopped", 4)
            # “写完这章就停”（2026-11-02，F04）：stage4 会写完当前章、标完成、
            # 状态回 pending 并写 paused_at，然后返回 False。
            # **必须在这里拦**——再往下就是自动重试分支，会把刚停下的流水线重新拉起来。
            _st_n = progress.data.get("stages", {}).get(str(n), {}) or {}
            if _st_n.get("paused_at"):
                print(f"[orchestrator] 阶段{n} 已按作者要求在本章结束后停手"
                      f"（{_st_n['paused_at']}）；点运行会从断点继续")
                try:
                    _st_n.pop("paused_at", None)
                    progress.save()
                except Exception:                            # noqa: BLE001
                    pass
                return _finalize("paused", 4)
            if ok:
                # 完成判定挂产物（2026-10-11 甲2）：0 行/缺失产物不许标"完成"。
                # 判定域与写入端一致（阶段产物以相对路径写在进程 CWD 下）。
                _gate_err = artifact_gate(n, progress)
                if _gate_err:
                    print(f"[orchestrator] 阶段{n} {_gate_err}")
                    return _finalize("failed", 1)
                # 后置钩子统一走 _post_stage（快照 / 素材体检 / 自动重写 / 审稿门 / 校对）。
                # 抽成函数的理由见其 docstring：原先写在这一分支里，导致
                # “首次失败 → 自动重试成功”的路径整块跳过 —— 包括本该停下来
                # 等人工审稿的 review_after_stage4。
                _code = _post_stage(n)
                if _code is not None:
                    # 3 = 等人工审阅；其他非零 = 后置检查失败（审稿门 fail-closed，P0-2）
                    return _finalize("waiting_review" if _code == 3 else "failed", _code)
            if not ok:
                # 自动重试（默认开）：阶段失败后自动重试，减少人工干预。
                # 整段包 try/except：重试是**失败兜底机制**，它自己绝不能成为最脆的一环。
                # 任何异常（含历史存量缺陷）都必须收敛为“退出码 1 + runs 已收尾”，
                # 而不是穿透 run() 把 runs 留在 status='running' 脏状态。
                try:
                    gates = cfg.get("gates", {}) or {}
                    retry_delay = float(gates.get("auto_retry_delay_seconds", 3))
                    retry_backoff = float(gates.get("auto_retry_backoff", 2))
                    retry_count = 0
                    # 截断类失败不重试（见 should_auto_retry）：判据来自
                    # data/state/truncated/last.json —— 本次阶段开始之后有没有新的截断标记。
                    from utils import truncation
                    stage_started = _stage_started_iso
                    while True:
                        _truncated = truncation.after(stage_started)
                        # 非可重试错误（400/401/403/404/模型不可用）不重试：判据在
                        # utils.error_contract，原因来自 progress.error + 逐章失败原因。
                        _err_text = error_contract.stage_error_text(progress, n)
                        _do, _why = should_auto_retry(gates, retry_count, _truncated, _err_text)
                        if not _do:
                            if _why:
                                print("[orchestrator] 不自动重试：%s" % _why)
                            break
                        retry_count += 1
                        # 记录重试次数到 progress.json（GUI 可显示"自动重试中"）
                        progress.set_stage(n, "retrying", retry_count=retry_count,
                                           retry_started_at=datetime.now().strftime("%Y-%m-%dT%H:%M:%S"))
                        delay = retry_delay * (retry_backoff ** (retry_count - 1))
                        print(f"[orchestrator] 阶段{n} 失败，第{retry_count}次自动重试（等待 {delay:.0f}s）...")
                        time.sleep(delay)
                        # 重试前检查停止请求
                        if _stop_requested():
                            print("[orchestrator] 重试前收到停止请求，中断")
                            return _finalize("stopped", 4)
                        # 重试前检查预算熔断
                        _code = _budget_gate(f"（阶段{n} 重试前）")
                        if _code is not None:
                            return _finalize("paused", _code)
                        # 执行重试
                        ok, msg = STAGES[n].run_stage(cfg, proj, progress, db, cost, client=client,
                                                      run_id=run_id, **_extra)
                        print(f"[orchestrator] 阶段{n} 重试结果: {msg}")
                        if ok:
                            break
                except Exception as e:                      # noqa: BLE001
                    print(f"[orchestrator] 自动重试过程异常（已兜底，不中断收尾）: "
                          f"{type(e).__name__}: {e}")
                    ok = False
                if not ok:
                    if cfg.get("gates", {}).get("pause_on_failure", True):
                        print(f"[orchestrator] 阶段失败（已重试 {retry_count} 次），暂停等待处理（可重跑或人工介入）")
                        return _finalize("failed", 1)
                else:
                    # 重试成功 → 后置钩子**必须照跑**（审稿门 / 校对 / 自动重写都在里面）。
                    # 漏了这一步，"重试成功的阶段"就偷偷降级成"只跑了 run_stage"。
                    print(f"[orchestrator] 阶段{n} 重试后成功，补跑后置动作")
                    # 与首次成功路径同语义：停止请求先于后置钩子生效（P0-4）
                    if _stop_requested():
                        print("[orchestrator] 重试成功后收到停止请求，中断")
                        return _finalize("stopped", 4)
                    _code = _post_stage(n)
                    if _code is not None:
                        # 3 = 等人工审阅；其他非零 = 后置检查失败（审稿门 fail-closed，P0-2）
                        return _finalize("waiting_review" if _code == 3 else "failed", _code)
            # 阶段末尾的预算检查（S10 修复）。
            #
            # 此处原先只 `print` 一个状态就往下走 —— 计算了 `state` 却从不据此停机，
            # 是死代码。后果：熔断**只在下一阶段启动前**生效，而最后一个阶段
            # （阶段8 Markdown 导出）跑完后 `state == "pause"` 会被直接吞掉，
            # 最终 `_finalize("done", 0)` 宣告"全部完成"，GUI 显示成功。
            # 实际已超预算，属**静默失败**。现在与阶段起始处的熔断保持同一语义。
            _code = _budget_gate(f"（阶段{n} 结束后）")
            if _code is not None:
                return _finalize("paused", _code)
            _detail = cost.status_detail(run_id)
            print(f"[orchestrator] 当前成本: {_detail['spent_yuan']:.4f} 元"
                  f"（状态 {_detail['state']}）"
                  f"｜本 run 累计 token: {_detail['tokens']}")

        # 件4：质量验收闸门（gates.quality_gate，默认开）。
        #
        # 为什么必须在宣告“全部完成”**之前**跑：
        # 本项目最忌讳的失败是“门禁失守还盖绿灯”—— 明鉴悲剧（五十万字债）就是
        # 完成通知发出后才发现整批章节是垃圾。章节产物存在 ≠ 章节产物合格。
        # 这里复用 quality_checklist.py（确定性、零 token），非零退出即红阻断。
        #
        # 只在**全流程**收尾跑（only_stage 为空且没有章范围）：单阶段重跑
        # （--stage N）或单章重跑（chapters=[N]）时全书未必齐备，拿整书清单
        # 去拦单章重跑是误伤（2026-11-04：单章重跑曾被它整轮判失败）。
        #
        # 自由模式同理（2026-11-19 抓到）：`stages=[1]`（GUI 勾一道工序）也是
        # “全书未必齐备”的情形，但原先只看 only_stage → 跑完阶段 1 就触发整书
        # 质量验收，一章还没写 → 40 章全判缺失 → 把成功的阶段判成失败。
        # 口径：**本次跑到最后一个阶段**（或默认全流程）才做收尾验收。
        _last_stage_no = max(STAGES)
        _reaches_end = (not stages) or (max(stages) >= _last_stage_no)
        if (only_stage is None and not chapters and _reaches_end
                and cfg.get("gates", {}).get("quality_gate", True)):
            try:
                import subprocess
                print("\n[orchestrator] 质量验收闸门：运行 scripts/quality_checklist.py ...")
                # 脚本按**自身位置**定位，不靠 cwd（2026-11-19 实测）：原先写相对路径
                # "scripts/quality_checklist.py"，cwd 一换（用户从别处启动、或 --root
                # 指向别的工作区）就 `can't open file` 退出码 2 → 把**跑通的阶段判成
                # 质量未过**。数据仍按 cwd 读（quality_checklist 内部用相对 data/），
                # 所以 cwd 不能改成脚本目录。
                _qc = Path(__file__).resolve().parent / "quality_checklist.py"
                rc = subprocess.call([sys.executable, str(_qc)])
                if rc != 0:
                    # 把清单未过项变成可作答的问题（2026-11-19，总账第 6 条剩下的一半）：
                    # 只报告退 1 的话，界面上作者只知道"没过"，不知道"要不要为这章做什么"。
                    try:
                        from utils import ask as _ask
                        _added, _skipped = _ask.collect_quality_questions(".")
                        if _added:
                            print(f"[orchestrator] 要你定的事：新增 {_added} 条"
                                  "（章节没过质量清单，界面“要你定的事”里答）")
                    except Exception as _e:                     # noqa: BLE001
                        print(f"[orchestrator] 清单转问题失败（不影响判定）: "
                              f"{type(_e).__name__}: {_e}")
                    print(f"[orchestrator] 🔴 质量验收未通过（退出码 {rc}）→ **阻断完成状态**；"
                          "请按上面的问题清单修复后重跑（可用 --stage N 定点重跑）")
                    return _finalize("failed", 1)
                print("[orchestrator] 🟢 质量验收通过")
            except Exception as e:                              # noqa: BLE001
                # 闸门自身坏掉（脚本缺失/环境异常）→ 大声告警但放行：
                # 已完成的书不该因一次工具故障被判不合格（失败要可解释，不能靠误伤）。
                print(f"[orchestrator] ⚠️ 质量验收闸门执行异常，已放行（请人工核对）: "
                      f"{type(e).__name__}: {e}")

        print("\n[orchestrator] 全部阶段完成 ✅")
        return _finalize("done", 0)
    finally:
        # 兜底幂等补偿：正常路径已 _finalize 过 → 此处的 UPDATE 命中 0 行、无副作用；
        # 异常穿透路径（含未来新增的崩溃点）→ 把残留的 status='running' 脏行收敛为 'crashed'。
        # 读侧（nf_api /costs/streaming）不再需要靠“绕过 running 过滤”来容错。
        if not finished and run_id is not None:
            try:
                if db.finish_run_if_running(run_id, "crashed"):
                    print(f"[orchestrator] 检测到异常退出，已将 run {run_id} 标记为 crashed")
            except Exception as e:                          # noqa: BLE001
                print(f"[orchestrator] 警告：崩溃兜底收尾失败: {e}")
        try:
            run_lock.release()      # 未持有 / 别人持有 → 各自的 no-op / pid 比对，安全
        except Exception as e:                          # noqa: BLE001
            print(f"[orchestrator] 警告：释放运行锁失败: {e}")
        db.close()


def main():
    parser = argparse.ArgumentParser(description="NovelForge 主调度器")
    parser.add_argument("--from", dest="from_stage", type=int, default=None,
                        help="起始阶段（从第 N 件跑到底；默认 1）")
    parser.add_argument("--stage", type=int, default=None, help="只运行指定阶段")
    parser.add_argument("--stages", default=None, metavar="3,5,7",
                        help="自由模式：只跑勾选的这几件，按序执行（如 3,5,7）。"
                             "与 --from / --stage 互斥——同时给会报错，不猜意图")
    parser.add_argument("--chapters", default=None, metavar="1-3",
                        help="阶段 4 只写这几章：1-3 或 1,3,5 或 1-3,7"
                             "（不填=全部未完成章）。只缩范围，不改断点续跑判据")
    parser.add_argument("--verbose", action="store_true", help="输出详细调试信息（LLM 请求/响应摘要、阶段内部状态）")
    parser.add_argument("--dry-run", action="store_true", help="预演模式：跳过所有 LLM 调用和文件写入，只打印将执行的操作")
    args = parser.parse_args()
    # 解析与互斥判断都在 utils.stage_select（纯函数，单测不拉整条 stage 链）
    try:
        stages = parse_stages(args.stages) if args.stages is not None else None
    except ValueError as e:
        parser.error(str(e))
    conflict = mutual_exclusion_error(stages,
                                      from_given=args.from_stage is not None,
                                      only_stage=args.stage)
    if conflict:
        parser.error(conflict)
    from_stage = args.from_stage if args.from_stage is not None else 1
    try:
        chapter_scope = s4.parse_chapter_scope(args.chapters)
    except ValueError as e:
        parser.error(str(e))
    if args.verbose:
        print("[orchestrator] verbose 模式已开启")
    if args.dry_run:
        print("[orchestrator] dry-run 模式已开启（跳过 LLM 调用和文件写入）")
    # 书稿数据结构迁移（C3）：与 nf_api 同一份判据。直接敲 CLI 绕过了桌面端，
    # 所以这里也要拦 —— 数据比代码新还硬跑，烧的是 token、坏的是书稿。
    try:
        from utils.workspace_migrate import ensure as _wm_ensure
        # orchestrator 全程按 **CWD 相对**读写（progress.json / data/ 皆然），
        # 所以这里也用 CWD 定根 —— 拿脚本所在目录定根会去迁另一个项目的书稿。
        _wm_ok, _wm_rep = _wm_ensure(Path.cwd())
        if not _wm_ok:
            print("[orchestrator] 已停止：书稿数据结构检查未通过（原因见上面的 [migrate] 行）。")
            print("[orchestrator] 处置：python scripts/data_migrate.py 看状态；"
                  "数据比代码新时升级程序，或 python scripts/snapshot.py --restore <快照> --yes 回退。")
            # 退出码 5 = 数据结构拒绝。**不能用 2**：2 在本入口已表示“预算熔断”，
            # 共用会让同一份日志里的失败原因无法分辨。
            sys.exit(5)
    except Exception as _wm_e:                              # noqa: BLE001
        print(f"[orchestrator] 数据结构检查跳过（不影响运行）: {_wm_e}")
    sys.exit(run(from_stage, args.stage, verbose=args.verbose,
                 dry_run=args.dry_run, stages=stages, chapters=chapter_scope))


if __name__ == "__main__":
    main()
