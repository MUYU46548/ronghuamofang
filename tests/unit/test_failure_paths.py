# -*- coding: utf-8 -*-
"""F1~F8 失败路径回归：堵住\u300cFakeClient 恒 exit_code=0\u300d的最大盲区。

## 背景（2026-09-19 审查报告 H5）

全仓 22 个 `result["exit_code"] != 0` 分支在测试里**一次都没走到过**。
`FakeClient` 永远成功，于是\u300c子会话失败 → 标记章节失败 → 阶段失败 →
自动重试 → 预算熔断 / 用户停止\u300d这条**兜底链路**完全是纸面承诺。

比覆盖率低更危险的是\u300c声称覆盖 > 实际覆盖\u300d——它制造虚假安全感。
本用例是该结论的正面回应：**主动把系统打坏，看它是不是按承诺的方式坏。**

## 覆盖清单

| 编号 | 目标 | 断言的是行为，不是代码长相 |
|------|------|--------------------------|
| F1 | 阶段失败 → 重试 | `retry_count` 真实递增；重试次数符合 `auto_retry_max_rounds` |
| F2 | 重试异常不外泄 | `run()` 返回而非抛；`runs` 无 `running` 脏行 |
| F3 | 重试-预算熔断 | 超预算 → exit=2，且 `progress.budget.paused=True` |
| F4 | 重试-用户停止 | stop 置位 → exit=4，状态 `stopped` |
| F5 | stage4 逐章失败隔离 | 单章失败被 `mark_chapter_failed` 记录，**不拖垮整阶段** |
| F6 | 未定义名静态检测 | 等价 `ruff F821` 的 pyflakes 门禁零 error |
| F7 | seedWorkspace 升级 | 旧 `.seeded` workspace 升级后 scripts/prompts 被刷新 |
| F8 | approve/reject 审批门 | 打回后下游产物被清、状态被重置、标记被撤销 |

## 隔离策略

所有 Python 侧用例在**临时项目根**跑（与项目既有策略一致），
真实 `data/`、`logs/`、`config/` 零污染。F7 在临时 AppData 目录跑。

用法：python tests/unit/test_failure_paths.py
"""
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import traceback
from pathlib import Path

# 本文件会把**子进程的输出**（可能含 emoji：如 quality_gate 的 ❌/✅）原样打印出来，
# 而 stdout 是管道时 Python 用本地编码（本机 cp936）→ 打印失败详情本身会
# UnicodeEncodeError，于是"某个用例失败"变成"报告失败时崩掉"，真正的原因被掩盖
# （2026-10-03 实测：F6 的真实失败原因被这条打印异常吃掉）。
# 统一按项目惯例切成 UTF-8。
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")   # noqa: E402
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8")   # noqa: E402

REPO = Path(__file__).resolve().parents[2]
PASS = 0
FAIL = 0

# 沙箱需要的脚本（缺一即 import 失败）。与 test_orchestrator_retry.py 同源。
NEEDED_SCRIPTS = (
    "orchestrator.py", "stage1_consolidate.py", "stage2_outline.py",
    "stage3_chapter_outline.py", "stage4_writing.py", "stage5_check.py",
    "stage6_polish.py", "stage7_convert.py", "stage8_markdown_export.py",
    "snapshot.py", "material_review.py", "auto_rewrite.py",
    "chapter_review.py", "proofread.py", "approve.py", "reject.py",
)


def check(cond, label, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS  {label}")
    else:
        FAIL += 1
        print(f"  FAIL  {label}  {detail}")


def build_sandbox(prefix="nf_fail_", gates_extra="", budget_limit=300):
    """搭一个最小可跑的临时项目根。"""
    root = Path(tempfile.mkdtemp(prefix=prefix))
    (root / "scripts").mkdir(parents=True, exist_ok=True)
    (root / "config").mkdir(exist_ok=True)
    for sub in ("data/state", "data/outline/chapters", "data/setting",
                "data/chapters/raw", "data/chapters/checked",
                "data/chapters/refined", "logs"):
        (root / sub).mkdir(parents=True, exist_ok=True)
    # 提示词必须真实复制：stage4 等阶段会 load_template("stageN_*.md")，
    # 缺文件会 FileNotFoundError —— 那是**测试环境问题**，不是被测缺陷。
    if (REPO / "prompts").is_dir():
        shutil.copytree(REPO / "prompts", root / "prompts",
                        ignore=shutil.ignore_patterns("__pycache__", "history"))

    shutil.copytree(REPO / "scripts" / "utils", root / "scripts" / "utils",
                    ignore=shutil.ignore_patterns("__pycache__"))
    for name in NEEDED_SCRIPTS:
        src = REPO / "scripts" / name
        if src.exists():
            shutil.copy(src, root / "scripts" / name)

    (root / "config" / "system.yaml").write_text(
        "engine: direct\n"
        "providers:\n  tokenhub:\n    available_models:\n    - glm-5\n"
        "model:\n  default:\n    provider: tokenhub\n    id: glm-5\n"
        f"budget:\n  limit_yuan: {budget_limit}\n  warn_ratio: 0.7\n"
        "gates:\n"
        "  auto_retry: true\n"
        "  auto_retry_max_rounds: 2\n"
        "  auto_retry_delay_seconds: 0\n"
        "  auto_retry_backoff: 1\n"
        "  pause_on_failure: true\n"
        "  require_approval: []\n"
        + gates_extra, encoding="utf-8")
    (root / "config" / "project.yaml").write_text(
        "book:\n  name: 失败路径测试书\n  genre: 测试\n  chapters: 2\n",
        encoding="utf-8")
    return root


def run_py(root, code, timeout=180):
    """在沙箱里跑一段 python，返回 (payload, stdout, stderr)。"""
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True,
                          text=True, encoding="utf-8", errors="replace",
                          timeout=timeout)
    out = proc.stdout or ""
    if "__RESULT__" not in out:
        return None, out, proc.stderr or ""
    try:
        payload = json.loads(out.split("__RESULT__", 1)[1].splitlines()[0])
    except (ValueError, IndexError):
        return None, out, proc.stderr or ""
    return payload, out, proc.stderr or ""


# ====================================================================== F1 + F2
def case_f1_f2():
    """F1 重试计数递增；F2 异常不外泄、无 running 脏行。"""
    print("\n【F1/F2】阶段恒失败 → 重试计数 + 异常收敛")
    root = build_sandbox("nf_f1_")
    code = f'''
import sys, json, sqlite3, os
sys.path.insert(0, r"{root / 'scripts'}")
sys.path.insert(0, r"{root}")
os.chdir(r"{root}")
import orchestrator as O
from utils.progress_manager import ProgressManager

CALLS = {{"n": 0}}

class AlwaysFailStage:
    @staticmethod
    def run_stage(cfg, proj, progress, db, cost, client=None, task_dir=None, run_id=None):
        CALLS["n"] += 1
        return False, "模拟阶段失败"

O.STAGES = {{n: AlwaysFailStage for n in range(1, 10)}}
O.load_config = lambda: ({{"gates": {{"auto_retry": True, "auto_retry_max_rounds": 2,
                                     "auto_retry_delay_seconds": 0, "auto_retry_backoff": 1,
                                     "pause_on_failure": True, "require_approval": []}},
                          "budget": {{"limit_yuan": 300, "warn_ratio": 0.7}}}},
                         {{"book": {{"name": "失败路径测试书"}}}})
O.snap = type("S", (), {{"snapshot": staticmethod(lambda lbl: None)}})()
O._stop_requested = lambda: False

err = None
try:
    rc = O.run(from_stage=1, only_stage=1)
except Exception as e:
    rc = None; err = type(e).__name__ + ": " + str(e)

con = sqlite3.connect(r"{root / 'logs' / 'runs.db'}")
rows = con.execute("SELECT id, status FROM runs").fetchall()
con.close()
pm = ProgressManager(r"{root / 'data' / 'state' / 'progress.json'}")
st = pm.data["stages"]["1"]
print("__RESULT__" + json.dumps({{
    "rc": rc, "err": err, "calls": CALLS["n"], "rows": rows,
    "retry_count": st.get("retry_count"),
    "stage_status": st.get("status"),
}}))
'''
    p, out, errout = run_py(root, code)
    if p is None:
        check(False, "F1/F2 子进程产出结果", f"stdout={out[-500:]} stderr={errout[-500:]}")
        return
    print(f"  退出码={p['rc']} 异常={p['err']} 阶段调用={p['calls']} "
          f"retry_count={p['retry_count']} runs={p['rows']}")
    check(p["err"] is None, "F2 run() 未抛异常（失败被收敛为退出码）", f"实际={p['err']}")
    check(p["rc"] == 1, "F2 退出码 1（阶段失败暂停）", f"实际={p['rc']}")
    statuses = [r[1] for r in p["rows"]]
    check("running" not in statuses, "F2 runs 表无残留 running 脏行", f"实际={statuses}")
    check(statuses and statuses[-1] == "failed",
          "F2 runs 末行状态为 failed", f"实际={statuses}")
    # 首次执行 + 2 轮重试 = 3
    check(p["calls"] == 3, "F1 阶段被调用 3 次（首次 + 2 轮重试）",
          f"实际={p['calls']}")
    check(p["retry_count"] == 2, "F1 progress.retry_count 递增到 2（走满上限）",
          f"实际={p['retry_count']}")


# ====================================================================== F3
def case_f3():
    """F3 重试成功但烧钱 → 阶段末尾的预算检查熔断 → exit=2 + budget.paused。

    采用\u300c重试后成功\u300d而非\u300c恒失败\u300d：恒失败会在**重试循环内部**先因预算
    返回 paused（那条路径由 F3b 覆盖）。本用例针对阶段循环**末尾**的
    常规熔断检查（orchestrator.py 的 `state, spent = cost.status(run_id)` 段），
    两条路径语义不同，都要验。
    """
    print("\n【F3】阶段完成但超预算 → 熔断 exit=2")
    root = build_sandbox("nf_f3_", budget_limit=1)
    code = f'''
import sys, json, sqlite3, os
sys.path.insert(0, r"{root / 'scripts'}")
sys.path.insert(0, r"{root}")
os.chdir(r"{root}")
import orchestrator as O
from utils.progress_manager import ProgressManager

CALLS = {{"n": 0}}

class OkStage:
    @staticmethod
    def run_stage(cfg, proj, progress, db, cost, client=None, task_dir=None, run_id=None):
        CALLS["n"] += 1
        # 关键：阶段"成功"但**真的花了钱**（999 元，远超 1 元限额）。
        # 若不在这里记账，末尾的 cost.status() 永远是 ok，测不到熔断。
        cost.db.log_cost(run_id, 1, 0, "glm-5", 1000, 1000, 999.0)
        return True, "模拟阶段成功"

O.STAGES = {{n: OkStage for n in range(1, 10)}}
O.load_config = lambda: ({{"gates": {{"auto_retry": True, "auto_retry_max_rounds": 2,
                                     "auto_retry_delay_seconds": 0, "auto_retry_backoff": 1,
                                     "pause_on_failure": True, "require_approval": []}},
                          "budget": {{"limit_yuan": 1, "warn_ratio": 0.7}}}},
                         {{"book": {{"name": "失败路径测试书"}}}})
O.snap = type("S", (), {{"snapshot": staticmethod(lambda lbl: None)}})()
O._stop_requested = lambda: False

err = None
try:
    # 注意用 from_stage=1 且跑多阶段：末尾预算检查在 `_finalize("done", 0)` **之前**，
    # 熔断窗口发生在**下一阶段启动前**。只在 order 还有下一阶段时才可观测。
    rc = O.run(from_stage=1, only_stage=None)
except Exception as e:
    rc = None; err = type(e).__name__ + ": " + str(e)

con = sqlite3.connect(r"{root / 'logs' / 'runs.db'}")
rows = con.execute("SELECT id, status FROM runs").fetchall()
con.close()
pm = ProgressManager(r"{root / 'data' / 'state' / 'progress.json'}")
print("__RESULT__" + json.dumps({{
    "rc": rc, "err": err, "rows": rows, "calls": CALLS["n"],
    "paused": bool((pm.data.get("budget") or {{}}).get("paused")),
}}))
'''
    p, out, errout = run_py(root, code)
    if p is None:
        check(False, "F3 子进程产出结果", f"stdout={out[-500:]} stderr={errout[-500:]}")
        return
    print(f"  退出码={p['rc']} 异常={p['err']} 阶段调用={p['calls']} "
          f"budget.paused={p['paused']} runs={p['rows']}")
    check(p["err"] is None, "F3 熔断路径无异常", f"实际={p['err']}")
    check(p["rc"] == 2, "F3 退出码 2（预算熔断）", f"实际={p['rc']}")
    check(p["paused"] is True, "F3 progress.budget.paused 被置位（GUI 可见）",
          f"实际={p['paused']}")
    check(p["calls"] == 1, "F3 熔断后不再启动后续阶段（只跑了第 1 个）",
          f"实际={p['calls']}")
    statuses = [r[1] for r in p["rows"]]
    check("running" not in statuses, "F3 runs 无残留 running", f"实际={statuses}")
    check(statuses and statuses[-1] == "paused", "F3 runs 末行状态为 paused",
          f"实际={statuses}")

    # --- F3c：**最后一个阶段**超预算 → 阶段末尾检查必须熔断（S10）
    #
    # 这是本组最关键的一条，也是最难构造的一条：
    #   · “失败 → 重试前检查”由 F3b 覆盖；
    #   · “非末阶段成功后 → 下一阶段启动前检查”由上面的 F3 覆盖
    #     （阶段1 成功后进入阶段2 前被拦）。
    #   · 唯独“**最后一个阶段**成功且烧钱”没有下一阶段可拦 ——
    #     只能靠阶段循环**末尾**那次检查。而它此前只 print 不停机（S10），
    #     于是 run() 走到 `_finalize("done", 0)` 宣告"全部完成"，GUI 显示成功，
    #     实际已超预算 → 静默失败。
    #
    # 构造：only_stage=8（最后一站），阶段 8 自己烧掉超预算的钱并返回成功。
    # 期望：exit=2 + runs.status='paused'，而不是 exit=0 + 'done'。
    print("\n【F3c】最后一站（阶段8）超预算 → 末尾检查必须熔断（S10 回归）")
    root_c = build_sandbox("nf_f3c_", budget_limit=1)
    code_c = f'''
import sys, json, sqlite3, os
sys.path.insert(0, r"{root_c / 'scripts'}")
sys.path.insert(0, r"{root_c}")
os.chdir(r"{root_c}")
import orchestrator as O
from utils.progress_manager import ProgressManager

class LastStage:
    @staticmethod
    def run_stage(cfg, proj, progress, db, cost, client=None, task_dir=None, run_id=None):
        # 阶段 8 成功，但花掉 999 元（限额 1 元）
        cost.db.log_cost(run_id, 8, 0, "glm-5", 1000, 1000, 999.0)
        return True, "模拟末阶段成功"

O.STAGES = {{n: LastStage for n in range(1, 10)}}
O.load_config = lambda: ({{"gates": {{"auto_retry": True, "auto_retry_max_rounds": 2,
                                     "auto_retry_delay_seconds": 0, "auto_retry_backoff": 1,
                                     "pause_on_failure": True, "require_approval": []}},
                          "budget": {{"limit_yuan": 1, "warn_ratio": 0.7}}}},
                         {{"book": {{"name": "失败路径测试书"}}}})
O.snap = type("S", (), {{"snapshot": staticmethod(lambda lbl: None)}})()
O._stop_requested = lambda: False

err = None
try:
    rc = O.run(from_stage=8, only_stage=8)
except Exception as e:
    rc = None; err = type(e).__name__ + ": " + str(e)
con = sqlite3.connect(r"{root_c / 'logs' / 'runs.db'}")
rows = con.execute("SELECT id, status FROM runs").fetchall()
con.close()
pm = ProgressManager(r"{root_c / 'data' / 'state' / 'progress.json'}")
print("__RESULT__" + json.dumps({{
    "rc": rc, "err": err, "rows": rows,
    "paused": bool((pm.data.get("budget") or {{}}).get("paused")),
    "st8": pm.stage_status(8),
}}))
'''
    pc, outc, errc = run_py(root_c, code_c)
    if pc is None:
        check(False, "F3c 子进程产出结果",
              f"stdout={outc[-500:]} stderr={errc[-500:]}")
    else:
        print(f"  退出码={pc['rc']} 异常={pc['err']} runs={pc['rows']} "
              f"paused={pc['paused']} st8={pc['st8']}")
        check(pc["err"] is None, "F3c 末阶段熔断路径无异常", f"实际={pc['err']}")
        check(pc["rc"] == 2,
              "F3c 最后一站超预算 → 退出码 2（不是 0\u300c全部完成\u300d）",
              f"实际={pc['rc']}（0 = 静默宣告成功，S10 缺陷）")
        check([r[1] for r in pc["rows"]][-1] == "paused",
              "F3c runs 末行状态为 paused（不是 done）", f"实际={pc['rows']}")
        check(pc["paused"] is True, "F3c budget.paused 置位（GUI 可提示）",
              f"实际={pc['paused']}")

    # F3b：恒失败 + 超预算 → 走**重试循环内部**的熔断分支（另一条路径）
    print("\n【F3b】重试循环内部预算熔断")
    root_b = build_sandbox("nf_f3b_", budget_limit=1)
    code_b = f'''
import sys, json, sqlite3, os
sys.path.insert(0, r"{root_b / 'scripts'}")
sys.path.insert(0, r"{root_b}")
os.chdir(r"{root_b}")
import orchestrator as O
from utils.progress_manager import ProgressManager

class FailStage:
    @staticmethod
    def run_stage(cfg, proj, progress, db, cost, client=None, task_dir=None, run_id=None):
        # 阶段自己"烧掉"超预算的钱，然后失败 → 重试循环内的熔断检查命中
        cost.db.log_cost(run_id, 1, 0, "glm-5", 1000, 1000, 999.0)
        return False, "模拟阶段失败"

O.STAGES = {{n: FailStage for n in range(1, 10)}}
O.load_config = lambda: ({{"gates": {{"auto_retry": True, "auto_retry_max_rounds": 2,
                                     "auto_retry_delay_seconds": 0, "auto_retry_backoff": 1,
                                     "pause_on_failure": True, "require_approval": []}},
                          "budget": {{"limit_yuan": 1, "warn_ratio": 0.7}}}},
                         {{"book": {{"name": "失败路径测试书"}}}})
O.snap = type("S", (), {{"snapshot": staticmethod(lambda lbl: None)}})()
O._stop_requested = lambda: False

err = None
try:
    rc = O.run(from_stage=1, only_stage=1)
except Exception as e:
    rc = None; err = type(e).__name__ + ": " + str(e)
con = sqlite3.connect(r"{root_b / 'logs' / 'runs.db'}")
rows = con.execute("SELECT id, status FROM runs").fetchall()
con.close()
pm = ProgressManager(r"{root_b / 'data' / 'state' / 'progress.json'}")
print("__RESULT__" + json.dumps({{
    "rc": rc, "err": err, "rows": rows,
    "paused": bool((pm.data.get("budget") or {{}}).get("paused")),
}}))
'''
    pb, outb, errb = run_py(root_b, code_b)
    if pb is None:
        check(False, "F3b 子进程产出结果", f"stdout={outb[-500:]} stderr={errb[-500:]}")
    else:
        print(f"  退出码={pb['rc']} 异常={pb['err']} runs={pb['rows']}")
        check(pb["err"] is None, "F3b 熔断路径无异常", f"实际={pb['err']}")
        check(pb["rc"] == 2, "F3b 退出码 2（重试循环内熔断）", f"实际={pb['rc']}")
        check(pb["paused"] is True, "F3b budget.paused 置位", f"实际={pb['paused']}")
        check([r[1] for r in pb["rows"]][-1] == "paused",
              "F3b runs 末行状态为 paused", f"实际={pb['rows']}")


# ====================================================================== F4
def case_f4():
    """F4 重试前用户停止 → exit=4 + stopped。"""
    print("\n【F4】重试前用户停止 → exit=4")
    root = build_sandbox("nf_f4_")
    code = f'''
import sys, json, sqlite3, os
sys.path.insert(0, r"{root / 'scripts'}")
sys.path.insert(0, r"{root}")
os.chdir(r"{root}")
import orchestrator as O

CALLS = {{"n": 0}}
class AlwaysFailStage:
    @staticmethod
    def run_stage(cfg, proj, progress, db, cost, client=None, task_dir=None, run_id=None):
        CALLS["n"] += 1
        return False, "模拟阶段失败"

O.STAGES = {{n: AlwaysFailStage for n in range(1, 10)}}
O.load_config = lambda: ({{"gates": {{"auto_retry": True, "auto_retry_max_rounds": 2,
                                     "auto_retry_delay_seconds": 0, "auto_retry_backoff": 1,
                                     "pause_on_failure": True, "require_approval": []}},
                          "budget": {{"limit_yuan": 300, "warn_ratio": 0.7}}}},
                         {{"book": {{"name": "失败路径测试书"}}}})
O.snap = type("S", (), {{"snapshot": staticmethod(lambda lbl: None)}})()
# 首次失败后、进入重试循环前的停止检查即返回 True
O._stop_requested = lambda: True

err = None
try:
    rc = O.run(from_stage=1, only_stage=1)
except Exception as e:
    rc = None; err = type(e).__name__ + ": " + str(e)

con = sqlite3.connect(r"{root / 'logs' / 'runs.db'}")
rows = con.execute("SELECT id, status FROM runs").fetchall()
con.close()
print("__RESULT__" + json.dumps({{"rc": rc, "err": err, "calls": CALLS["n"], "rows": rows}}))
'''
    p, out, errout = run_py(root, code)
    if p is None:
        check(False, "F4 子进程产出结果", f"stdout={out[-500:]} stderr={errout[-500:]}")
        return
    print(f"  退出码={p['rc']} 异常={p['err']} 阶段调用={p['calls']} runs={p['rows']}")
    check(p["err"] is None, "F4 停止路径无异常", f"实际={p['err']}")
    check(p["rc"] == 4, "F4 退出码 4（用户停止）", f"实际={p['rc']}")
    statuses = [r[1] for r in p["rows"]]
    check(statuses and statuses[-1] == "stopped", "F4 runs 末行状态为 stopped",
          f"实际={statuses}")
    check("running" not in statuses, "F4 runs 无残留 running", f"实际={statuses}")
    # 初始阶段开始前检查 _stop_requested() 即返回 True → 阶段一次都没启动。
    # 这比“跑完再停”更强：停止生效在最前，不产生任何额外花费。
    check(p["calls"] == 0, "F4 停止请求在阶段启动前即生效（零额外调用）",
          f"实际={p['calls']}")


# ====================================================================== F5
def case_f5():
    """F5 stage4 逐章失败隔离：一章失败不拖垮整阶段；重试后成功则阶段完成。"""
    print("\n【F5】stage4 逐章失败隔离 + 重试后成功")
    root = build_sandbox("nf_f5_")
    code = f'''
import sys, json, os, shutil
sys.path.insert(0, r"{root / 'scripts'}")
sys.path.insert(0, r"{root}")
os.chdir(r"{root}")
import yaml
from utils.file_io import read_text, write_text
from utils.progress_manager import ProgressManager
from utils.failing_client import FailingClient
import stage4_writing as s4

cfg = yaml.safe_load(read_text("config/system.yaml"))
proj = yaml.safe_load(read_text("config/project.yaml"))
proj["book"]["chapters"] = 2

# 造两章大纲，让 stage4 有活可干
for n in (1, 2):
    write_text("data/outline/chapters/%02d.md" % n,
               "# 第%d章 大纲（fake）\\n\\n- 核心事件：推进\\n- 涉及角色：测试角色\\n- 功能：承接\\n" % n)
write_text("data/setting/setting.json", '{{"characters":[],"world":{{}},"plot_fragments":[],"timeline":[]}}')

pm = ProgressManager("data/state/progress.json")

# 真账本（2026-11-29 补）：失败也必须在 chapter_log 里留行。
# 真机教训：125 次 run 里 22 次 failed，其中 16 次账本里**完全没有章节行**，
# 剩下 24 行全是 status='ok' + error=NULL —— “失败模式归类”在账本上做不了。
from utils.db import RunDB
db = RunDB("logs/runs.db")
run_id = db.start_run("from=4 only=4")

# ① 第 1 章失败：只让 stage4 的第 1 次调用失败 → 第1章 failed、第2章成功
c1 = FailingClient(fail_on=["stage4"], fail_times=1)
ok1, msg1 = s4.run_stage(cfg, proj, pm, db, None, client=c1,
                         task_dir="data/state/tasks", run_id=run_id)
failed1 = pm.failed_chapters(4)
# 账本里该 run 的行（章节号 → status/error）
log1 = [dict(zip(("ch", "status", "error"),
                 r)) for r in db.conn.execute(
    "SELECT chapter, status, error FROM chapter_log WHERE run_id=? ORDER BY chapter",
    (run_id,)).fetchall()]

# ② 重跑：客户端现在正常，失败的章节应被补写
c2 = FailingClient()   # 不启用失败
c2.fail_on = []        # 全部放行（等价 FakeClient）
ok2, msg2 = s4.run_stage(cfg, proj, pm, db, None, client=c2,
                         task_dir="data/state/tasks", run_id=run_id)
failed2 = pm.failed_chapters(4)
log2 = [dict(zip(("ch", "status", "error"),
                 r)) for r in db.conn.execute(
    "SELECT chapter, status, error FROM chapter_log WHERE run_id=? ORDER BY chapter",
    (run_id,)).fetchall()]
raw = sorted(p.name for p in __import__("pathlib").Path("data/chapters/raw").glob("*.md"))
print("__RESULT__" + json.dumps({{
    "ok1": ok1, "msg1": msg1, "failed1": failed1,
    "ok2": ok2, "msg2": msg2, "failed2": failed2, "raw": raw,
    "log1": log1, "log2": log2,
}}))
'''
    p, out, errout = run_py(root, code)
    if p is None:
        check(False, "F5 子进程产出结果", f"stdout={out[-800:]} stderr={errout[-800:]}")
        return
    print(f"  ① ok={p['ok1']} msg={p['msg1']} failed={p['failed1']}")
    print(f"  ② ok={p['ok2']} msg={p['msg2']} failed={p['failed2']} raw={p['raw']}")
    check(p["ok1"] is False, "F5 有章节失败时阶段返回 False（不谎报成功）")
    # failed_chapters 返回 dict 列表（n/error/attempts），断言章号集合而非对象相等
    check([f["n"] for f in p["failed1"]] == [1],
          "F5 仅第 1 章被标记失败（失败被精确隔离）",
          f"实际={p['failed1']}")
    check(p["failed1"] and "失败" in (p["failed1"][0].get("error") or ""),
          "F5 失败原因被记录（可诊断，不再只是“退出码非零”）",
          f"实际={p['failed1']}")
    # 2026-11-03 错误契约：失败原因必须带出上游报文/异常，而不是一句通用的
    # "子会话退出码非零" —— FakeClient 的失败分支有自己的说明，就要原样带出来。
    check(p["failed1"] and "模拟失败" in (p["failed1"][0].get("error") or ""),
          "F5 失败原因来自底层（不被 stage 层压成通用文案）",
          f"实际={p['failed1']}")
    check(p["failed1"][0].get("attempts") == 1, "F5 失败尝试次数被记录",
          f"实际={p['failed1']}")
    check("01.md" in p["raw"], "F5 第 2 章仍被正常写出（单章失败不阻断其余章节）",
          f"实际={p['raw']}")
    check(p["ok2"] is True, "F5 重试后全部成功 → 阶段返回 True")
    check(p["failed2"] == [], "F5 失败清单被清空", f"实际={p['failed2']}")
    check(p["raw"] == ["01.md", "02.md"], "F5 两章产物齐备", f"实际={p['raw']}")

    # ---- 2026-11-29 新判据：失败必须进账本（真机挖出来的缺口）----
    log1 = {r["ch"]: r for r in (p.get("log1") or [])}
    check(1 in log1, "F5b 失败的章在 chapter_log 里有行（不再只写成功路径）",
          f"实际={p.get('log1')}")
    check(log1.get(1, {}).get("status") == "failed",
          "F5b 失败行的 status 是 failed（不是 ok）", f"实际={log1.get(1)}")
    check(bool(log1.get(1, {}).get("error")),
          "F5b 失败行带原因（error 非空，可做失败模式归类）",
          f"实际={log1.get(1)}")
    log2 = {r["ch"]: r for r in (p.get("log2") or [])}
    check(log2.get(1, {}).get("status") == "ok",
          "F5c 重跑成功后该行被顶成 ok（同一 run/章不留下矛盾行）",
          f"实际={log2.get(1)}")
    check(len([r for r in (p.get("log2") or []) if r["ch"] == 1]) == 1,
          "F5c 同一章在账本里只有一行（UNIQUE 约束生效，失败不叠加）",
          f"实际={p.get('log2')}")


# ====================================================================== F6
def case_f6():
    """F6 静态门禁：等价 ruff --select F821，零 undefined name。"""
    print("\n【F6】未定义名静态检测（ruff F821 等价门禁）")
    proc = subprocess.run(
        [sys.executable, str(REPO / "scripts" / "quality_gate.py")],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        cwd=str(REPO))
    out = (proc.stdout or "") + (proc.stderr or "")
    print("  " + out.strip().replace("\n", "\n  ")[-600:])
    check(proc.returncode == 0, "F6 质量门禁退出码 0（BLOCK 为 0）",
          f"实际={proc.returncode}")
    check("BLOCK（未定义名）: 0" in out, "F6 报告\u300c未定义名: 0\u300d",
          out[-300:])
    # 反向验证：把缺陷塞进一个真文件，门禁必须变红。
    # ⚠️ 2026-11-28：探针**必须写在自己的临时目录里**，不能写进真仓库的 scripts/。
    # 原来它写 `REPO/scripts/_gate_probe.py` 再 unlink —— 串行跑没事，全量并行后
    # 与 `test_outline_branches_api_http`（它 `copytree(REPO/scripts)`）撞车：
    # 对方复制到这个文件的瞬间它被删掉 → `shutil.Error: No such file`。
    # 门禁判据本身是"pyflakes 能检出未定义名"，与探针在哪个目录无关。
    probe_dir = Path(tempfile.mkdtemp(prefix="nf_gate_probe_"))
    probe = probe_dir / "_gate_probe.py"
    try:
        probe.write_text("# -*- coding: utf-8 -*-\n"
                         "def f():\n    return undefined_symbol_xyz\n",
                         encoding="utf-8")
        proc2 = subprocess.run(
            [sys.executable, "-m", "pyflakes", str(probe)],
            capture_output=True, text=True, encoding="utf-8", errors="replace")
        check("undefined name" in (proc2.stdout or ""),
              "F6 反向验证：注入未定义名后门禁能检出（不是空门禁）",
              f"实际输出={proc2.stdout!r}")
    finally:
        probe.unlink(missing_ok=True)
        shutil.rmtree(probe_dir, ignore_errors=True)


# ====================================================================== F7
def case_f7():
    """F7 seedWorkspace 升级：旧工作区升级后 scripts/prompts 被刷新。

    这是**Node 侧**逻辑（console/main/index.js），用 node 子进程 +
    临时 AppData 目录验证，不启动 Electron GUI。
    """
    print("\n【F7】seedWorkspace 升级刷新（旧 .seeded 工作区）")
    src = (REPO / "console" / "main" / "index.js").read_text(encoding="utf-8")

    # 静态检查：源码层面必须同时具备“版本标记”与“刷新”能力
    has_version_marker = "SEED_VERSION" in src and ".seed-version" in src
    has_unconditional_return = 'if (fs.existsSync(path.join(ws, ".seeded"))) return;' in src
    check(has_version_marker,
          "F7 存在种子版本标记（可判断是否需要刷新）",
          "未找到 SEED_VERSION / .seed-version")
    check(not has_unconditional_return,
          "F7 seedWorkspace 不再在 .seeded 存在时无条件提前返回（老工作区可升级）",
          "仍存在旧的 early-return 写法")
    check("data" not in re.search(r"SEED_CODE_DIRS\s*=\s*\[[^\]]*\]", src or "").group(0)
          if re.search(r"SEED_CODE_DIRS\s*=\s*\[[^\]]*\]", src) else False,
          "F7 刷新目录白名单**不含** data/（用户产物永不被覆盖）",
          "SEED_CODE_DIRS 里出现了 data")

    # 行为验证：抽取真实函数体到 node 里跑（不启动 Electron）
    node = shutil.which("node")
    if not node:
        check(True, "F7 跳过 node 行为验证（环境无 node）")
        return

    fn_start = src.find("function seedWorkspace()")
    fn_end = src.find("\n}", fn_start)
    check(fn_start > 0 and fn_end > fn_start,
          "F7 能从 index.js 抽取 seedWorkspace 函数体")
    if fn_start < 0 or fn_end < fn_start:
        return
    fn_body = src[fn_start:fn_end + 2]

    # 0.6.7 出厂清单：seedWorkspace 调用了同文件里的两个小函数
    # （listFilesUnder / recordFactoryManifest），抽取函数体跑探针时必须**一并带上**，
    # 否则探针里 ReferenceError（函数未定义）→ __RESULT__ 永远不出现，
    # 表现成“F7 node 探测产出结果”失败（2026-10-07 实测）。
    helper_src = []
    # 2026-11-29：copyMissingOnly / listFilesUnder 现在调 seedSkipDir/seedSkipFile
    # （播种不许拷 __pycache__），探针必须把它们一并带上 —— 否则 ReferenceError，
    # 表现成“node 探测产出结果”失败。两个 function + 两个 const 名单都要。
    for hname in ("function listFilesUnder(", "function copyMissingOnly(",
                  # 2026-11-29：copyMissingOnly / listFilesUnder 调 seedSkipDir/seedSkipFile
                  #（播种不许拷 __pycache__，见 index.js 里 SEED_SKIP_DIRS 的说明）。
                  "function seedSkipDir(", "function seedSkipFile(",
                  # 2026-12-30：配置播种不拷本机私密文件（*.local.yaml / project.yaml 等）
                  "function seedSkipConfig(",
                  "function sha256OfFile(", "function countCodeDrift(",
                  "function recordFactoryManifest(", "function migrateConfigKeys(",
                  "function ensureEnhancedMode(",
                  # 2026-11-28：顶层提示词的升级判据要拿"上一版官方原文"当参照，
                  # 参照必须在 force 刷新之前抓（见该函数头注释）。
                  "function snapshotFactoryShas("):
        hs = src.find(hname)
        he = src.find("\n}", hs)
        check(hs > 0 and he > hs, "F7 能抽取 seedWorkspace 的辅助函数 " + hname,
              "未找到 " + hname)
        if hs > 0 and he > hs:
            helper_src.append(src[hs:he + 2])

    # 2026-11-29：常量名单（SEED_SKIP_*）是 copyMissingOnly / listFilesUnder 的依赖，
    # 探针里缺它们就是 ReferenceError。**不能**跟函数一起用 `find("\n}")` 抽 ——
    # `const X = new Set([...])` 是多行、且结尾没有 `}`，那样会从 const 一路截到
    # 下一个函数的结尾，抽进一段语法垃圾（本次红的真因）。
    # 判据：每种常量都用它自己的结束记号精确匹配。
    for cname, cpat in (
        ("SEED_SKIP_DIRS", r"const SEED_SKIP_DIRS = new Set\(\[.*?\]\);"),
        ("SEED_SKIP_FILE_RE", r"const SEED_SKIP_FILE_RE = /[^\n]+/i;"),
        ("SEED_CONFIG_SKIP_RE", r"const SEED_CONFIG_SKIP_RE = /[^\n]+/i;"),
    ):
        m = re.search(cpat, src, re.S)
        check(m is not None, "F7 能抽取常量名单 " + cname, "未匹配到 " + cname)
        if m:
            helper_src.append(m.group(0))

    # 漏登记检测（2026-11-28 加）：seedWorkspace 里调用的每个**同文件顶层函数**
    # 都必须在上面那份名单里，否则探针跑起来就是 ReferenceError，
    # 表现成"F7 node 探测产出结果"失败 —— 报错指向探针，不指向真正的原因。
    # 本次就是这么红的：新加 snapshotFactoryShas 没登记。
    defined = set(re.findall(r"(?m)^function (\w+)\(", src))
    listed = {h[len("function "):-1] for h in (
        "function listFilesUnder(", "function copyMissingOnly(",
        "function seedSkipDir(", "function seedSkipFile(",
        "function seedSkipConfig(",
        "function sha256OfFile(", "function countCodeDrift(",
        "function recordFactoryManifest(", "function migrateConfigKeys(",
        "function ensureEnhancedMode(", "function snapshotFactoryShas(")}
    # 常量名单同样要抽（const SEED_SKIP_* 是 copyMissingOnly/listFilesUnder 的依赖）。
    # 判据：代码里定义了、而抽取列表里没有的 → 报漏登记（而不是等探针 ReferenceError）。
    listed_consts = {"SEED_SKIP_DIRS", "SEED_SKIP_FILE_RE", "SEED_CONFIG_SKIP_RE"}
    defined_consts = set(re.findall(
        r"(?m)^const (SEED_(?:SKIP|CONFIG_SKIP)_\w+) = ", src))
    check("F7 暴露给探针的常量名单都已登记",
          defined_consts <= listed_consts,
          "漏登记常量：" + ", ".join(sorted(defined_consts - listed_consts))
          if defined_consts - listed_consts else "")
    called = set(re.findall(r"(?m)(?<![\w.])([a-z]\w*)\(", fn_body))
    missing = sorted((called & defined) - listed)
    check("F7 seedWorkspace 调用的同文件函数都已登记到抽取名单",
          not missing, "漏登记：" + ", ".join(missing) if missing else "")
    # 配置键级升级（2026-10-26）依赖同文件的常量表 —— 只抽函数不抽常量，
    # 探针里会 ReferenceError: SEED_CONFIG_MIGRATIONS is not defined。
    mig = re.search(r"const SEED_CONFIG_MIGRATIONS = \[.*?\n\];", src, re.S)
    check(mig is not None, "F7 能抽取 SEED_CONFIG_MIGRATIONS 常量表")
    if mig:
        helper_src.append(mig.group(0))
    helper_body = "\n".join(helper_src) + "\n"

    probe = Path(tempfile.mkdtemp(prefix="nf_seed_"))
    try:
        # payload：打包态的 process.resourcesPath/payload（seedWorkspace 从此读）
        # 所以 NEW 文件必须放在 probe/payload/ 下
        payload = probe / "payload"
        (payload / "scripts").mkdir(parents=True, exist_ok=True)
        (payload / "scripts" / "orchestrator.py").write_text("# NEW-CODE\n", encoding="utf-8")
        (payload / "prompts").mkdir(parents=True, exist_ok=True)
        (payload / "prompts" / "stage4.md").write_text("NEW-PROMPT\n", encoding="utf-8")
        # 新版新增的模板 + 出厂副本（后者必须随版本刷新）
        (payload / "prompts" / "stage5.md").write_text("NEW-STAGE5\n", encoding="utf-8")
        (payload / "prompts" / "stage6.md").write_text("NEW-STAGE6\n", encoding="utf-8")
        (payload / "prompts" / "factory").mkdir(parents=True, exist_ok=True)
        (payload / "prompts" / "factory" / "stage4.md").write_text(
            "NEW-FACTORY\n", encoding="utf-8")
        (payload / "config").mkdir(parents=True, exist_ok=True)
        (payload / "config" / "system.yaml").write_text("engine: new\n", encoding="utf-8")
        (payload / "config" / "new_feature.yaml").write_text("added: true\n",
                                                          encoding="utf-8")

        ws = probe / "workspace"
        # 模拟老工作区：旧代码 + 用户改过的 config + 用户 data + 旧版本标记
        (ws / "scripts").mkdir(parents=True, exist_ok=True)
        (ws / "scripts" / "orchestrator.py").write_text("# OLD-CODE\n", encoding="utf-8")
        (ws / "config").mkdir(parents=True, exist_ok=True)
        (ws / "config" / "project.yaml").write_text("book:\n  name: 我的书\n",
                                                    encoding="utf-8")
        # 用户改过的提示词（2026-10-31：升级不得覆盖）+ 旧出厂副本（应被刷新）
        (ws / "prompts").mkdir(parents=True, exist_ok=True)
        (ws / "prompts" / "stage4.md").write_text("USER-EDITED-PROMPT\n",
                                                 encoding="utf-8")
        (ws / "prompts" / "stage5.md").write_text("OLD-STAGE5\n", encoding="utf-8")
        (ws / "prompts" / "factory").mkdir(parents=True, exist_ok=True)
        (ws / "prompts" / "factory" / "stage4.md").write_text("OLD-FACTORY\n",
                                                             encoding="utf-8")
        (ws / "data" / "chapters" / "raw").mkdir(parents=True, exist_ok=True)
        (ws / "data" / "chapters" / "raw" / "01.md").write_text("用户章节\n",
                                                              encoding="utf-8")
        (ws / ".seeded").write_text("1", encoding="utf-8")
        (ws / ".seed-version").write_text("1", encoding="utf-8")   # 落后于当前版本

        # 出厂清单（决定“这个文件用户改没改过”）：
        #   · stage4.md 记一个**与当前内容不同**的 sha → 判“用户改过”→ 保留
        #   · stage5.md 记它自己的真实 sha       → 判“没动过”  → 跟随新版更新
        (ws / "data" / "state").mkdir(parents=True, exist_ok=True)
        (ws / "data" / "state" / "factory_manifest.json").write_text(
            json.dumps({"seed_version": 1, "files": {
                "prompts/stage4.md":
                    hashlib.sha256(b"OLDPROMPT-WHAT-WAS-SEEDED\n").hexdigest(),
                # 必须读**磁盘上的真实字节**：Windows 下 write_text 会把 \n 写成 \r\n，
                # 直接拿 b"OLD-STAGE5\n" 算 sha 会与文件内容不符（第一版就这么假红了）
                "prompts/stage5.md":
                    hashlib.sha256((ws / "prompts" / "stage5.md").read_bytes()).hexdigest(),
            }}, ensure_ascii=False), encoding="utf-8")

        script = probe / "run.cjs"
        script.write_text(
            "const fs = require('fs');\n"
            "const path = require('path');\n"
            f"const ROOT = {json.dumps(str(probe)).replace(chr(92), '/')};\n"
            f"const WORKSPACE = {json.dumps(str(ws)).replace(chr(92), '/')};\n"
            "const isPackaged = true;\n"
            # 2026-11-03：seedWorkspace 新增 app.getVersion()（情形 ④：安装包版本变了
            # 就刷新代码，不再只认人工 bump 的 SEED_VERSION）。stub 必须给这个方法，
            # 否则探针 ReferenceError → __RESULT__ 不出现，整条 F7 假红。
            "const app = { getPath: () => WORKSPACE, getVersion: () => '9.9.9' };\n"
            "process.resourcesPath = ROOT;\n"
            "function getWorkspaceDir() { return WORKSPACE };\n"
            # 2026-10-04 Step 4c 根修：seedWorkspace 新增依赖（显式配置的项目根
            # 不播种）。probe 环境 = 打包态默认工作区 → source 恒为 'default'，
            # 播种流程照旧，F7 的行为断言不变。
            "function getWorkspaceSource() { return 'default' };\n"
            + re.search(r"const SEED_VERSION = \d+;", src).group(0) + "\n"
            + re.search(r"const SEED_CODE_DIRS = \[[^\]]*\];", src).group(0) + "\n"
            + re.search(r"const SEED_CONFIG_DIR = \"[^\"]*\";", src).group(0) + "\n"
            + re.search(r"const SEED_KEEP_USER_EDITS = \[[^\]]*\];",
                        src).group(0) + "\n"
            + re.search(r"const SEED_FORCE_REFRESH_SUBDIRS = \[[^\]]*\];",
                        src).group(0) + "\n"
            # 2026-11-05：产品说明类文件（kickoff）随版本刷新 —— 也是 seedWorkspace
            # 依赖的常量；漏抽 → 探针 ReferenceError → __RESULT__ 不出现（假红）。
            + re.search(r"const SEED_FORCE_REFRESH_FILES = \[[^\]]*\];",
                        src).group(0) + "\n"
            # 2026-11-28：主进程用模块常量的方式引入提示词升级判据
            # （`const promptRefreshMod = require("./promptRefresh");`），
            # 函数体被抽出来后没有那行 require → ReferenceError。
            # 这里**真的去 load 那个模块**（而不是在探针里另写一份以假乱真的判据）：
            # 探针验的必须是产品里跑的那份逻辑，否则用例绿了也不代表功能对。
            + "const promptRefreshMod = require(%s);\n"
              % json.dumps(str(REPO / "console" / "main" / "promptRefresh.js")
                           .replace("\\", "/"))
            + helper_body
            + fn_body + "\n"
            "seedWorkspace();\n"
            "const rd = (p) => { try { return fs.readFileSync(p, 'utf8').trim(); }"
            " catch (e) { return '<缺失>'; } };\n"
            "console.log('__RESULT__' + JSON.stringify({\n"
            "  orch: rd(path.join(WORKSPACE, 'scripts', 'orchestrator.py')),\n"
            "  prompt: rd(path.join(WORKSPACE, 'prompts', 'stage4.md')),\n"
            "  addedPrompt: rd(path.join(WORKSPACE, 'prompts', 'stage6.md')),\n"
            "  updatedPrompt: rd(path.join(WORKSPACE, 'prompts', 'stage5.md')),\n"
            "  factoryPrompt: rd(path.join(WORKSPACE, 'prompts', 'factory', 'stage4.md')),\n"
            "  userConfig: rd(path.join(WORKSPACE, 'config', 'project.yaml')),\n"
            "  newConfig: rd(path.join(WORKSPACE, 'config', 'new_feature.yaml')),\n"
            "  userChapter: rd(path.join(WORKSPACE, 'data', 'chapters', 'raw', '01.md')),\n"
            "  seedVersion: rd(path.join(WORKSPACE, '.seed-version')),\n"
            "  manifest: rd(path.join(WORKSPACE, 'data', 'state', 'factory_manifest.json')),\n"
            "}));\n",
            encoding="utf-8")
        proc = subprocess.run([node, str(script)], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=60)
        out = proc.stdout or ""
        if "__RESULT__" not in out:
            check(False, "F7 node 探测产出结果",
                  f"stdout={out[-400:]} stderr={(proc.stderr or '')[-400:]}")
            return
        payload = json.loads(out.split("__RESULT__", 1)[1].splitlines()[0])
        print(f"  代码={payload['orch']!r} 提示词={payload['prompt']!r} "
              f"用户config={payload['userConfig']!r}")
        print(f"  新增config={payload['newConfig']!r} 用户章节={payload['userChapter']!r} "
              f"版本={payload['seedVersion']!r}")
        check(payload["orch"] == "# NEW-CODE",
              "F7 升级后 scripts 被刷新为新版（老用户拿到新代码）",
              f"实际={payload['orch']!r}")
        # 2026-10-31 用户拍板：升级**不再覆盖**用户改过的提示词。
        check(payload["prompt"] == "USER-EDITED-PROMPT",
              "F7 升级后用户改过的提示词**保留**（提示词是创作资产，不是纯代码）",
              f"实际={payload['prompt']!r}")
        check(payload.get("addedPrompt") == "NEW-STAGE6",
              "F7 新版**新增**的模板补到位（只补缺 ≠ 不更新）",
              f"实际={payload.get('addedPrompt')!r}")
        check(payload.get("updatedPrompt") == "NEW-STAGE5",
              "F7 用户没动过的旧模板**跟随版本更新**（官方提示词修复能到用户手里）",
              f"实际={payload.get('updatedPrompt')!r}")
        check(payload.get("factoryPrompt") == "NEW-FACTORY",
              "F7 出厂副本 factory/ 随版本刷新（否则\u300c还原默认\u300d给的是旧版提示词）",
              f"实际={payload.get('factoryPrompt')!r}")
        check(payload["userConfig"].startswith("book:"),
              "F7 用户改过的 config/project.yaml **不被覆盖**（书名不丢）",
              f"实际={payload['userConfig']!r}")
        check(payload["newConfig"] == "added: true",
              "F7 版本新增的配置文件被补充到位",
              f"实际={payload['newConfig']!r}")
        check(payload["userChapter"] == "用户章节",
              "F7 升级刷新绝不动用户 data/（不丢稿）",
              f"实际={payload['userChapter']!r}")
        # 从源码抽取的 SEED_VERSION 常量，测试不硬编码（否则每次 +1 都要改测试）
        seed_ver_match = re.search(r"const SEED_VERSION = (\d+);", src)
        current_seed_ver = seed_ver_match.group(1) if seed_ver_match else "3"
        check(payload["seedVersion"] == current_seed_ver,
              "F7 版本标记被写为当前种子版本（下次启动不再重复刷新）",
              f"实际={payload['seedVersion']!r}")
        # 0.6.7 出厂清单：真正复制过文件后必须落账（path + sha256 + seed_version）
        mani = payload.get("manifest", "")
        check("scripts/orchestrator.py" in mani
              and '"seed_version": %s' % current_seed_ver in mani
              and re.search(r'"scripts/orchestrator\.py":\s*"[0-9a-f]{64}"', mani),
              "F7 播种后写 data/state/factory_manifest.json（含被复制文件 sha256）",
              f"实际={mani[:200]!r}")

        # 幂等性（2026-11-03 语义变更）：工作区的 scripts/ **不是用户资产**。
        # 以前这条断言是"版本已是最新就不再覆盖（用户手改的代码保留）"——
        # 正是这条语义把 0.7.29/0.7.30 的整次发版静默吃掉了：工作区与 payload
        # 漂了 291 个文件，启动时一句"已是最新"就跳过，用户跑的还是首装那版。
        # 现在的判据是**内容**：与安装包不一致 → 以安装包为准；一致 → 一个字节不动。
        (ws / "scripts" / "orchestrator.py").write_text("# USER-PATCHED\n",
                                                        encoding="utf-8")
        proc2 = subprocess.run([node, str(script)], capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=60)
        out2 = proc2.stdout or ""
        if "__RESULT__" in out2:
            payload2 = json.loads(out2.split("__RESULT__", 1)[1].splitlines()[0])
            check(payload2["orch"] == "# NEW-CODE",
                  "F7 内容自检：工作区代码被改过 → 以安装包为准（代码不是用户资产）",
                  f"实际={payload2['orch']!r}")
            # 内容已经一致 → 再跑一次不该再写盘（幂等：不每启动都重刷一遍）
            before = (ws / "scripts" / "orchestrator.py").stat().st_mtime_ns
            proc2b = subprocess.run([node, str(script)], capture_output=True, text=True,
                                    encoding="utf-8", errors="replace", timeout=60)
            after = (ws / "scripts" / "orchestrator.py").stat().st_mtime_ns
            check("__RESULT__" in (proc2b.stdout or "") and before == after,
                  "F7 内容一致时不再重写（幂等，不每次启动都刷一遍）",
                  f"{before} → {after}")
        # 情形 ④（2026-11-03）：**种子版本没变**，只换安装包版本 → 代码也必须刷新。
        # 这是 0.7.29 / 0.7.30 被静默吃掉的路径：改了 scripts 却没 bump SEED_VERSION，
        # 新代码躺在 payload 里没人复制，工作区还在跑首装那一版（实测落后 291 个文件，
        # `utils/pause_flag.py` 都不存在 → “写完这章就停”必然 404）。
        (ws / "scripts" / "orchestrator.py").write_text("# OLD-AGAIN\n", encoding="utf-8")
        (ws / ".seed-version").write_text(current_seed_ver, encoding="utf-8")
        (ws / ".seed-app-version").write_text("0.0.1", encoding="utf-8")
        proc3 = subprocess.run([node, str(script)], capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=60)
        out3 = proc3.stdout or ""
        if "__RESULT__" in out3:
            payload3 = json.loads(out3.split("__RESULT__", 1)[1].splitlines()[0])
            check(payload3["orch"] == "# NEW-CODE",
                  "F7 安装包版本变了就刷新代码（种子版本没 bump 也不许静默吃掉整次发版）",
                  f"实际={payload3['orch']!r}")
        else:
            check(False, "F7 情形④探针产出结果", (proc3.stderr or "")[-300:])
    finally:
        shutil.rmtree(probe, ignore_errors=True)


# ====================================================================== F8
def case_f8():
    """F8 approve/reject 审批门：打回后下游产物被清、状态重置。"""
    print("\n【F8】approve/reject 审批门（打回清下游）")
    root = build_sandbox("nf_f8_")
    code = f'''
import sys, json, os
sys.path.insert(0, r"{root / 'scripts'}")
sys.path.insert(0, r"{root}")
os.chdir(r"{root}")
from pathlib import Path
from utils.file_io import write_text
from utils.progress_manager import ProgressManager
import approve as A
import reject as R

# 造 stage5 完成态 + 下游产物
for d in ("data/chapters/checked", "data/chapters/refined", "output"):
    Path(d).mkdir(parents=True, exist_ok=True)
    write_text(d + "/01.md", "产物\\n")
write_text("output/书.docx", "docx")

pm = ProgressManager("data/state/progress.json")
for n in (5, 6, 7):
    pm.data["stages"][str(n)]["status"] = "done"
pm.data["stages"]["5"]["approved"] = True
pm.data["stages"]["5"]["skipped"] = True          # 人工跳过标记也应在打回时清掉
pm.save()

before = {{
    "checked": Path("data/chapters/checked").exists(),
    "refined": Path("data/chapters/refined").exists(),
    "output": Path("output").exists(),
    "st5_approved": pm.data["stages"]["5"].get("approved"),
}}
# 打回 stage5（真实执行，非 dry-run）
ok, msgs = R.reject_stage(pm, 5, "测试打回", dry_run=False)
pm2 = ProgressManager("data/state/progress.json")
print("__RESULT__" + json.dumps({{
    "ok": ok, "msgs": msgs[-4:],
    "before": before,
    "after": {{
        "checked": Path("data/chapters/checked").exists(),
        "refined": Path("data/chapters/refined").exists(),
        "output": Path("output").exists(),
        "st5_status": pm2.data["stages"]["5"].get("status"),
        "st5_approved": pm2.data["stages"]["5"].get("approved"),
        "st5_skipped": pm2.data["stages"]["5"].get("skipped"),
        "st5_rejected": bool(pm2.data["stages"]["5"].get("rejected")),
        "st6_status": pm2.data["stages"]["6"].get("status"),
        "st7_status": pm2.data["stages"]["7"].get("status"),
    }},
}}, ensure_ascii=False))
'''
    p, out, errout = run_py(root, code)
    if p is None:
        check(False, "F8 子进程产出结果", f"stdout={out[-800:]} stderr={errout[-800:]}")
        return
    b, a = p["before"], p["after"]
    print(f"  打回前: {b}")
    print(f"  打回后: {a}")
    check(p["ok"] is True, "F8 reject_stage 返回成功")
    check(b["checked"] and b["refined"] and b["output"], "F8 前置：下游产物确实存在")
    check(not a["refined"], "F8 stage5 打回 → refined/ 被清（下游产物清理）")
    check(not a["output"], "F8 stage5 打回 → output/ 被清")
    # 注意：reject(5) 清掉了 checked —— 这是**符合设计**的。
    # reject 的语义是“重跑 stage5”，若 checked 保留，stage5 的断点逻辑
    # （`pending = [f for f in raw_files if not (checked/f.name).exists()]`）
    # 会把全部章节判为"已检查"而直接跳过 → 打回变成空操作。清掉才能真重跑。
    check(not a["checked"],
          "F8 stage5 打回 → checked/ 一并清除（否则断点逻辑会让重跑变空操作）",
          f"实际={a['checked']}")
    check(a["st5_status"] == "rejected", "F8 stage5 状态置为 rejected",
          f"实际={a['st5_status']}")
    check(a["st5_rejected"] is True, "F8 打回原因已记录（GUI 可显示）")
    check(a["st5_approved"] is None, "F8 stage5 审批标记被撤销（防误放行）",
          f"实际={a['st5_approved']}")
    check(a["st5_skipped"] is None, "F8 人工跳过标记被清（避免\u300c已跳过+已打回\u300d双徽标）",
          f"实际={a['st5_skipped']}")
    check(a["st6_status"] == "pending" and a["st7_status"] == "pending",
          "F8 下游阶段 6/7 状态被重置为 pending",
          f"实际=st6:{a['st6_status']} st7:{a['st7_status']}")

    # approve 侧：走**真实 CLI**（approve.py 无公开函数，只有 main()），
    # 比调私有接口更可信 —— 测的就是用户实际敲的那条命令。
    root2 = build_sandbox("nf_f8b_")
    sys.path.insert(0, str(REPO / "scripts"))
    from utils.progress_manager import ProgressManager
    proj_pm = ProgressManager(str(root2 / "data" / "state" / "progress.json"))
    proj_pm.data["stages"]["2"]["status"] = "done"
    proj_pm.save()

    def _approve_cmd(*extra):
        return subprocess.run(
            [sys.executable, str(root2 / "scripts" / "approve.py"), "--stage", "2", *extra],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            cwd=str(root2), timeout=60)

    r_ap = _approve_cmd()
    pm_a = ProgressManager(str(root2 / "data" / "state" / "progress.json"))
    check(r_ap.returncode == 0, "F8 approve.py --stage 2 退出码 0",
          f"实际={r_ap.returncode} {(r_ap.stderr or '')[-200:]}")
    check(pm_a.is_approved(2) is True, "F8 审批后 is_approved(2) 为真")
    check(pm_a.stage_status(2) == "done",
          "F8 审批不改动阶段状态（只置审批位）", f"实际={pm_a.stage_status(2)}")

    r_rv = _approve_cmd("--revoke")
    pm_b = ProgressManager(str(root2 / "data" / "state" / "progress.json"))
    check(r_rv.returncode == 0, "F8 approve.py --revoke 退出码 0",
          f"实际={r_rv.returncode}")
    check(pm_b.is_approved(2) is False, "F8 撤销后审批位被清")


# ============================================================ F9 (#9 打回范围)
def case_f9():
    """F9 reject 范围扩展到 stage1（修复单 #9）。

    背景：stage1 陪跑闸是合法审批点（gates.material_autonomy=false），用户实测
    `reject.py --stage 1` 被 "valid: 2-7" 挡在门外。同时\u300c打回 stage1 ≠ 空操作\u300d
    必须成立——setting.json/canon.json 若残留，stage1 的增量判据
    （_pending_material_paths 读两者判\u300c还有哪些素材没定稿\u300d）重跑恒判无待归并。
    """
    print("\n【F9】reject 范围（2-7 → 1-7；2026-10-27 补阶段 8）")
    sys.path.insert(0, str(REPO / "scripts"))
    import reject as R

    check(set(R.DOWNSTREAM_ARTIFACTS) == {1, 2, 3, 4, 5, 6, 7, 8},
          "F9 DOWNSTREAM_ARTIFACTS 覆盖 1-8 全阶段",
          sorted(R.DOWNSTREAM_ARTIFACTS))
    check(R.DOWNSTREAM_ARTIFACTS[8] == ["output/*_markdown", "output/*_markdown.bak"],
          "F9 打回阶段 8 只作废 Markdown 导出（不删 Word 成品）",
          R.DOWNSTREAM_ARTIFACTS.get(8))
    own1 = R.DOWNSTREAM_ARTIFACTS[1]
    check("data/setting/setting.json" in own1 and "data/setting/canon.json" in own1,
          "F9 stage1 清单含 setting.json + canon.json（否则重跑判\u300c无待归并\u300d空跑）",
          own1[:3])
    check("data/outline/global.md" in own1 and "data/chapters/refined" in own1,
          "F9 stage1 清单含下游大纲与章节产物（自+下游语义）")
    check(not any("history" in p for p in own1),
          "F9 不清 history 备份（打回留退路）", own1)
    api_src = (REPO / "scripts" / "nf_api.py").read_text(encoding="utf-8")
    # 报错口径由 utils.stage_artifacts.VALID_STAGES 生成（单一真源），不再写死字面量；
    # 这里钉住“用同一份 format 且旧字面量已消失”，防有人改回 1-7。
    check("stage 须为 %d-%d" in api_src and "stage 须为 1-7" not in api_src,
          "F9 HTTP /reject 报错口径同步为合法阶段集（1-8）")
    # 越界阶段：范围校验先于一切写操作，pm 传 None 也不会被用到
    ok_bad, msgs_bad = R.reject_stage(None, 99, "")
    check(ok_bad is False and any("1-8" in m for m in msgs_bad),
          "F9 越界阶段仍被拒且提示 1-8", msgs_bad)

    # ---- 行为面：沙盒里真打回 stage1 ----
    root = build_sandbox("nf_f9_")
    code = f'''
import sys, json, os
sys.path.insert(0, r"{root / 'scripts'}")
sys.path.insert(0, r"{root}")
os.chdir(r"{root}")
from pathlib import Path
from utils.file_io import write_text
from utils.progress_manager import ProgressManager
import reject as R

# 造 stage1~8 完成态 + stage1 自己与下游产物
for d in ("data/setting", "data/outline", "data/chapters/refined", "output"):
    Path(d).mkdir(parents=True, exist_ok=True)
for f in ("data/setting/setting.json", "data/setting/canon.json",
          "data/setting/material_review.md", "data/setting/vault_links.md",
          "data/setting/scraps_merge.json", "data/setting/scraps_merge_b01.json",
          "data/outline/global.md"):
    write_text(f, "{{}}")
write_text("data/chapters/refined/01.md", "x")
write_text("output/book.docx", "x")

pm = ProgressManager("data/state/progress.json")
for n in range(1, 9):
    pm.data["stages"][str(n)]["status"] = "done"
pm.data["stages"]["1"]["approved"] = True
pm.save()

ok, msgs = R.reject_stage(pm, 1, "重做素材归并", dry_run=False)
pm2 = ProgressManager("data/state/progress.json")
print("__RESULT__" + json.dumps({{
    "ok": ok,
    "unsupported": [m for m in msgs if "Unsupported" in m],
    "setting": Path("data/setting/setting.json").exists(),
    "canon": Path("data/setting/canon.json").exists(),
    "material_review": Path("data/setting/material_review.md").exists(),
    "vault_links": Path("data/setting/vault_links.md").exists(),
    "scraps": Path("data/setting/scraps_merge.json").exists(),
    "scraps_b01": Path("data/setting/scraps_merge_b01.json").exists(),
    "global": Path("data/outline/global.md").exists(),
    "refined": Path("data/chapters/refined").exists(),
    "st1_status": pm2.data["stages"]["1"].get("status"),
    "st1_approved": pm2.data["stages"]["1"].get("approved"),
    "st1_rejected": bool(pm2.data["stages"]["1"].get("rejected")),
    "st2": pm2.data["stages"]["2"].get("status"),
    "st8": pm2.data["stages"]["8"].get("status"),
    "next": [m for m in msgs if m.startswith("Next:")],
}}, ensure_ascii=False))
'''
    p, out, errout = run_py(root, code)
    if p is None:
        check(False, "F9 子进程产出结果", f"stdout={out[-800:]} stderr={errout[-800:]}")
        return
    print("  打回 stage1 后: " + json.dumps(
        {k: v for k, v in p.items() if k not in ("unsupported", "next")},
        ensure_ascii=False))
    check(p["ok"] is True, "F9 reject --stage 1 不再被范围校验拦下",
          f"unsupported={p['unsupported']}")
    check(not p["setting"] and not p["canon"],
          "F9 stage1 自己的产物被清（setting.json + canon.json）", p["setting"])
    check(not p["material_review"] and not p["vault_links"],
          "F9 体检报告与溯源索引一并清除", (p["material_review"], p["vault_links"]))
    check(not p["scraps"] and not p["scraps_b01"],
          "F9 碎片归并产物（含分批 glob）被清", (p["scraps"], p["scraps_b01"]))
    check(not p["global"], "F9 上游大纲作废（global.md 清除）", p["global"])
    check(not p["refined"], "F9 下游章节产物被清", p["refined"])
    check(p["st1_status"] == "rejected" and p["st1_rejected"] is True,
          "F9 stage1 状态置 rejected + 原因留档",
          (p["st1_status"], p["st1_rejected"]))
    check(p["st1_approved"] is None, "F9 stage1 审批位被撤销（防旧审批背书新产物）",
          p["st1_approved"])
    check(p["st2"] == "pending" and p["st8"] == "pending",
          "F9 下游 2..8 全部重置 pending", (p["st2"], p["st8"]))
    check(any("--from 1" in m for m in p["next"]), "F9 提示续跑命令 --from 1", p["next"])


# ====================================================================== S9
def case_s9():
    """S9（本轮 F3 用例暴露的新缺陷）：阶段键集与编排遍历范围失同步。

    `STAGE_KEYS` 原为 1~7，而 `orchestrator` 默认遍历 `range(from_stage, 9)`
    → 阶段 7 跑完后进入阶段 8，`orchestrator.py:213` 的
    `progress.stage_status(8)` 抛 `KeyError: '8'`，异常穿透 `run()`，
    `runs` 被兜底标为 `crashed`。**默认全流程的最后一站必崩。**

    断言的是\u300c阶段键集必须覆盖编排遍历范围\u300d+\u300c越界阶段不崩\u300d两条行为。
    """
    print("\n【S9】阶段键集与编排遍历范围对齐（KeyError: '8' 回归）")
    sys.path.insert(0, str(REPO / "scripts"))
    from utils.progress_manager import STAGE_KEYS, ProgressManager

    # 编排侧的遍历上界（阶段 8 是最后一站）。**2026-10-13 自由模式改了契约**：
    # 遍历不再内联在 orchestrator 里（原 `range(from_stage, 9)`），而是收敛到
    # `utils.stage_select.stage_order` —— 它是 --stages / --stage / --from 三选一的
    # 唯一来源（新单测 `test_stage_select` 也钉它）。断言改判**行为**（直接问
    # stage_order 默认跑到哪一站），不再刮 orchestrator 源码文本：换实现不会再假红，
    # 而本用例真正要守的“键集必须盖住编排遍历上界”原样保留。
    from utils.stage_select import stage_order
    default_order = list(stage_order(from_stage=1))
    check(default_order == list(range(1, 9)),
          "S9 默认全流程遍历 1..8（stage_order(from_stage=1)）", default_order)
    if default_order != list(range(1, 9)):
        return
    upper = max(default_order)              # 阶段 8 是最后一站
    declared = max(int(k) for k in STAGE_KEYS)
    print(f"  orchestrator 最大阶段号 = {upper}；STAGE_KEYS 最大 = {declared}")
    check(declared >= upper,
          f"S9 STAGE_KEYS 覆盖编排最大阶段号（{declared} >= {upper}）",
          f"缺口：阶段 {declared + 1}..{upper} 不在键集内 → 跑到处必 KeyError")

    # 行为验证 1：原崩溃点不再抛异常
    tmp = Path(tempfile.mkdtemp(prefix="nf_s9_"))
    try:
        pm = ProgressManager(str(tmp / "progress.json"))
        crashed = None
        try:
            pm.stage_status(upper)
            pm.set_stage(upper, "done")
        except Exception as e:                              # noqa: BLE001
            crashed = f"{type(e).__name__}: {e}"
        check(crashed is None,
              f"S9 stage_status({upper}) / set_stage({upper}) 不再抛异常",
              f"实际={crashed}")
        check(pm.stage_status(upper) == "done",
              "S9 阶段 8 状态可正常读写", f"实际={pm.stage_status(upper)}")

        # 行为验证 2：纵深防御 —— 完全越界的阶段号自动登记而非崩溃
        out_of_range = None
        try:
            pm.stage_status(99)
        except Exception as e:                              # noqa: BLE001
            out_of_range = f"{type(e).__name__}: {e}"
        check(out_of_range is None,
              "S9 纵深防御：未知阶段号自动登记而非 KeyError（防未来再次失同步）",
              f"实际={out_of_range}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    # 行为验证 3：reject 下游重置范围必须覆盖到最大阶段号
    rej_src = (REPO / "scripts" / "reject.py").read_text(encoding="utf-8")
    m2 = re.search(r"for n in range\(stage \+ 1,\s*(\d+)\)", rej_src)
    check(m2 is not None, "S9 能从 reject.py 抽到下游重置上界")
    if m2:
        rej_upper = int(m2.group(1)) - 1
        print(f"  reject 下游重置最大阶段号 = {rej_upper}")
        check(rej_upper >= upper,
              f"S9 reject 下游重置覆盖全部阶段（{rej_upper} >= {upper}）",
              f"缺口：阶段 {rej_upper + 1}..{upper} 打回后不会被重置")


def main():
    print("=" * 72)
    print("F1~F8 失败路径回归（FakeClient 恒成功盲区）")
    print("=" * 72)
    for fn in (case_f1_f2, case_f3, case_f4, case_f5, case_f6, case_f7,
               case_f8, case_f9, case_s9):
        try:
            fn()
        except Exception:
            print(f"\n  !! {fn.__name__} 执行异常：")
            traceback.print_exc()
            check(False, f"{fn.__name__} 不抛异常")
    print("\n" + "=" * 72)
    print(f"结果：PASS={PASS}  FAIL={FAIL}")
    print("=" * 72)
    return 1 if FAIL else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        traceback.print_exc()
        sys.exit(2)
