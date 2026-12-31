# -*- coding: utf-8 -*-
"""nfctl — Agent 面向的绒花墨坊只读控制台。

给外部 Agent（Hermes / WorkBuddy 等）一个薄而确定的入口，避免三件事：

  1. 手拼 curl —— 引号、URL 编码、超时、JSON 解析、连接拒绝的处理都得自己写；
  2. 逐个跑 status 类脚本再把结果手工拼起来；
  3. 靠猜理解 data/ 下的产物结构与命名。

**只读**：不写任何文件、不调 LLM、零 token。
跑阶段 / 审批 / 打回 / 改配置 / 改提示词 / 删改产物一律走既有脚本 ——
它们带着快照、备份、确认与审计逻辑（`reject.py`、`approve.py`、`snapshot.py` …），
在这里重造等于把那些保护绕过，所以刻意不做。

用法（workdir = 项目根，Python 用项目 .venv）：

    python scripts/nfctl.py status [--json]         # 一屏全景：项目/阶段/进度/成本/素材/产物
    python scripts/nfctl.py check  [--json]         # 环境自检：密钥/配置/端口/gates/重复键
    python scripts/nfctl.py doctor [--json]         # 数据一致性自检：产物完整性/孤儿文件/数据库
    python scripts/nfctl.py homo   [--json]         # 同质化/退化报告（stage4 自动生成，零 token 只读）
    python scripts/nfctl.py cliche [--chapter N|--file F] [--wordlist W]
                                     # 病灶词扫描（成书提炼⑦，零 token 只读；默认全书逐章）
    python scripts/nfctl.py reconcile [--json]
                                     # 索引与实物对账（登记表声称的篇数/日期 vs 盘上实物；零 token 只读）
    python scripts/nfctl.py serve  [--port 8766]    # 启动本地调试看板（零依赖）
    python scripts/nfctl.py api <GET路径> [--json]  # 只读转发到 nf_api（服务需在跑）
    python scripts/nfctl.py model-check [provider] [--live]
                                     # 换模型/换供应商前的通道自检（离线；--live 才发请求）

退出码：0 = 成功；1 = 参数或读取错误；2 = 后端不可用（仅 api 子命令）。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import socket
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
DEFAULT_ROOT = SCRIPTS_DIR.parent
sys.path.insert(0, str(SCRIPTS_DIR))

# 解释器守卫：裸 python 缺 PyYAML 时切 .venv 重跑（stderr 留痕，不污染 --json stdout）。
# 切不动就返回 False —— collect_check 会把它变成一条阻塞自检项，绝不静默降级。
from utils.interp_guard import ensure_working_python, missing_yaml_hint, has_yaml  # noqa: E402

_GUARD_OK = ensure_working_python("scripts/nfctl.py")
if not _GUARD_OK:
    sys.stderr.write("[nfctl] 解释器缺 PyYAML（未能切换 venv）：" + missing_yaml_hint() + "\n")

API_HOST = "127.0.0.1"
API_PORT = 8765
API_TIMEOUT = 8

# 与 orchestrator.STAGES 对应的人类可读名（仅用于展示，不参与任何判断）
STAGE_NAMES = {
    1: "素材→设定集",
    2: "整体大纲",
    3: "逐章大纲",
    4: "逐章写作",
    5: "逻辑检查",
    6: "润色",
    7: "Word 成品",
    8: "Markdown 分卷导出",
}


# ---------------------------------------------------------------- 基础工具
def _read_yaml(path: Path, default=None):
    """宽容读 YAML：文件缺失/语法坏都返回 default，绝不抛。"""
    try:
        import yaml
    except ImportError:
        return default
    try:
        with open(path, encoding="utf-8") as f:
            return yaml.safe_load(f)
    except Exception:
        return default


def _find_duplicate_keys(path: Path):
    """扫描 YAML 重复键，返回 [(行号, 键路径)]。

    为什么单独做这件事：YAML 的重复键**后者静默覆盖前者**，不报错、不告警。
    2026-09-23 实测踩到 —— config/system.yaml 的 gates.agent_mode 同时存在
    true 与 false，生效的是后面那个 false，而界面/代码里看着"设过了"。
    这类"看起来配好了、实际没生效"的坑必须能被机器一眼看出来。
    """
    try:
        import yaml
    except ImportError:
        return []
    try:
        node = yaml.compose(path.read_text(encoding="utf-8"))
    except Exception:
        return []
    dups = []

    def walk(n, prefix=""):
        if isinstance(n, yaml.MappingNode):
            seen = set()
            for k, v in n.value:
                key = str(getattr(k, "value", ""))
                if key in seen:
                    dups.append((k.start_mark.line + 1, prefix + key))
                seen.add(key)
                walk(v, prefix + key + ".")
        elif isinstance(n, yaml.SequenceNode):
            for item in n.value:
                walk(item, prefix)

    if node is not None:
        walk(node)
    return dups


def _count_files(dirpath: Path, pattern: str = "*.md", exclude=("README.md",)):
    """数目录下的产物文件。目录不存在 = 0（空项目是合法状态，不是错误）。"""
    if not dirpath.is_dir():
        return 0
    return sum(1 for p in dirpath.glob(pattern) if p.name not in exclude)


def _api_running(port: int = API_PORT) -> bool:
    """探测 nf_api 是否在监听（只连一下，不请求）。"""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.6)
        return s.connect_ex((API_HOST, port)) == 0


def _api_get(path: str, port: int = API_PORT):
    """只读转发 GET。返回 (ok, payload)；任何异常都变成 (False, {error})。"""
    url = "http://%s:%d%s" % (API_HOST, port, path)
    try:
        # 显式标注来源：Agent 调用（与 GUI 的 X-Mofang-Source: gui 区分开，
        # 便于 nf_api 侧审计/守卫按来源分流）
        req = urllib.request.Request(url, headers={"X-Mofang-Source": "agent"})
        with urllib.request.urlopen(req, timeout=API_TIMEOUT) as r:
            raw = r.read().decode("utf-8", "replace")
        try:
            return True, json.loads(raw)
        except json.JSONDecodeError:
            return True, {"raw": raw[:2000]}
    except urllib.error.HTTPError as e:
        try:
            body = json.loads(e.read().decode("utf-8", "replace"))
        except Exception:
            body = {"error": "HTTP %s" % e.code}
        return False, body
    except Exception as e:
        return False, {"error": "%s: %s" % (type(e).__name__, e)}


def _env_key_state(root: Path):
    """检查各 provider 声明的 api_key_env 是否已在 .env 里有非空值。

    **只报有无，绝不回显值**（密钥红线）。
    """
    sysconf = _read_yaml(root / "config" / "system.yaml", {}) or {}
    providers = sysconf.get("providers") or {}
    wanted = []
    if isinstance(providers, dict):
        for name, p in providers.items():
            if isinstance(p, dict) and p.get("api_key_env"):
                wanted.append((name, str(p["api_key_env"])))

    values = {}
    env_file = root / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                values[k.strip()] = v.strip()

    return {env_name: bool(values.get(env_name)) for _, env_name in wanted}, [e for _, e in wanted]


# ---------------------------------------------------------------- status
def collect_status(root: Path) -> dict:
    """离线全景（不需要 nf_api 在跑）。全部来自磁盘产物。"""
    proj = _read_yaml(root / "config" / "project.yaml", {}) or {}
    book = proj.get("book") or {}
    sysconf = _read_yaml(root / "config" / "system.yaml", {}) or {}
    gates = sysconf.get("gates") or {}

    out = {
        "root": str(root),
        "project": {
            "name": book.get("name"),
            "genre": book.get("genre"),
            "chapters": book.get("chapters"),
            "target_words": book.get("target_words"),
            "style": book.get("style"),
            "name_pending": (book.get("name") in (None, "", "（待填写）")),
        },
        "stage": {},
        "progress": {},
        "cost": {},
        "pending_approval": [],
        "materials": {},
        "setting": {},
        "artifacts": {},
        "api": {"running": _api_running(), "port": API_PORT},
    }

    # 阶段与进度（ProgressManager 只读使用；它的 save() 才是写）
    try:
        from utils.progress_manager import ProgressManager

        pm = ProgressManager(root / "data" / "state" / "progress.json")
        stages = {}
        for key, st in (pm.data.get("stages") or {}).items():
            stages[key] = {
                "status": st.get("status"),
                "approved": bool(st.get("approved", False)),
                "finished_at": st.get("finished_at"),
            }
        cur = pm.data.get("current_stage", 1)
        done_ch = pm.completed_chapters(4)
        out["stage"] = {
            "current": cur,
            "name": STAGE_NAMES.get(int(cur) if str(cur).isdigit() else 0, "?"),
            "stages": stages,
        }
        out["progress"] = {
            "chapters_done": len(done_ch),
            "chapters_failed": len(pm.failed_chapters(4)),
            "last_modified": pm.data.get("last_modified"),
        }
        budget = pm.budget()
        limit = budget.get("limit_yuan") or 0
        # cost_tracker 记账在 DB，progress.json 的 budget 只是 orchestrator 运行时快照旧值
        # 此处读 DB（source of truth），避免显示 ¥0.0 的 bug
        tokens_used, tokens_run = 0, None
        try:
            from utils.db import RunDB
            db = RunDB(str(root / "logs" / "runs.db"))
            spent = db.sum_cost() or 0.0
            # token 级熔断的观测面（2026-10-03）：hermes 下金额恒 0，
            # 只显示 ¥0.0/¥300 等于什么都没说 —— 而止烧阈值是**token**。
            tokens_run = db.conn.execute(
                "SELECT COALESCE(MAX(id),0) FROM runs").fetchone()[0] or None
            tokens_used = db.sum_tokens(tokens_run) if tokens_run else 0
            db.close()
        except Exception:
            spent = budget.get("spent_yuan") or 0.0
        from utils.cost_tracker import normalize_token_limit
        sysconf = _read_yaml(root / "config" / "system.yaml", {}) or {}
        # 引擎名进快照（2026-11-17）：下面“token 闸门/金额无效”的文案要按引擎说，
        # 写死 hermes 会在切到 dsh 后说错话（说错话 = 用户按错键调错阈值）。
        from utils.engine import resolve_engine
        out["engine"] = resolve_engine(sysconf)
        tl = normalize_token_limit((sysconf.get("budget") or {}).get("token_limit"))
        cap = int(tl.get("max_total_tokens") or 0) if tl.get("enabled") else 0
        out["cost"] = {
            "spent_yuan": round(float(spent), 4),
            "limit_yuan": limit,
            "ratio": round(float(spent) / limit, 4) if limit else None,
            "paused": bool(budget.get("paused")),
            "tokens_used": int(tokens_used),
            "tokens_run_id": tokens_run,
            "token_limit": tl,
            "token_cap": cap,
            "token_pct": (round(tokens_used / cap * 100, 2) if cap else None),
        }
        # 待人工确认 = “被 gates 要求审批”且“该阶段已完成”且“尚未审批”
        # 判据走 approval_stages（单一来源）—— 否则陪跑模式下 stage1 本该显示待审批，
        # 这里却看不到（config 的 require_approval 里并没有 1）。
        from utils.approval_policy import approval_stages
        for s in approval_stages(gates):
            st = stages.get(str(s)) or {}
            if st.get("status") == "done" and not st.get("approved"):
                out["pending_approval"].append(int(s))
    except Exception as e:
        out["stage"] = {"error": "%s: %s" % (type(e).__name__, e)}

    # 素材
    out["materials"] = {
        "raw_cards": _count_files(root / "materials" / "raw"),
        "scraps": _count_files(root / "materials" / "original_scraps"),
    }

    # 设定集：用 setting_schema.is_character 区分人物与非人物条目
    setting_file = root / "data" / "setting" / "setting.json"
    setting_info = {"exists": setting_file.exists()}
    if setting_file.exists():
        try:
            data = json.loads(setting_file.read_text(encoding="utf-8"))
            chars = data.get("characters") or []
            setting_info["entries"] = len(chars)
            try:
                from utils.setting_schema import is_character

                setting_info["characters"] = sum(1 for c in chars if is_character(c))
                setting_info["non_character"] = len(chars) - setting_info["characters"]
            except Exception:
                pass  # is_character 不可用时只报总数
            setting_info["world"] = len(data.get("world") or [])
            setting_info["plot_fragments"] = len(data.get("plot_fragments") or [])
        except Exception as e:
            setting_info["error"] = "%s: %s" % (type(e).__name__, e)
    out["setting"] = setting_info

    # 产物
    outline = root / "data" / "outline" / "global.md"
    chapters_dir = root / "data" / "chapters"
    word_files = sorted((root / "output").glob("*.docx")) if (root / "output").is_dir() else []
    out["artifacts"] = {
        "outline_exists": outline.exists(),
        "outline_chars": len(outline.read_text(encoding="utf-8", errors="replace")) if outline.exists() else 0,
        "chapters": {
            "raw": _count_files(chapters_dir / "raw"),
            "checked": _count_files(chapters_dir / "checked"),
            "refined": _count_files(chapters_dir / "refined"),
        },
        "word": [p.name for p in word_files],
    }
    return out


def render_status(s: dict) -> str:
    p, st, art = s["project"], s["stage"], s["artifacts"]
    lines = []
    lines.append("绒花墨坊 · %s" % (p.get("name") or "(未命名)"))
    if p.get("name_pending"):
        lines.append("  ! 书名仍是“（待填写）”—— config/project.yaml 尚未填")
    lines.append("  类型: %s   目标章数: %s   目标字数: %s" % (p.get("genre"), p.get("chapters"), p.get("target_words")))
    lines.append("  项目根: %s" % s["root"])

    lines.append("")
    if "error" in st:
        lines.append("阶段: 读取失败 —— %s" % st["error"])
    else:
        lines.append("当前阶段: %s · %s" % (st.get("current"), st.get("name")))
        mark = {"done": "[x]", "running": "[~]", "failed": "[!]", "pending": "[ ]",
                # engine: self —— 任务书已出，等外部把产物写到位（不是失败、也不是审批）
                "awaiting_external": "[外]"}
        for k in sorted((st.get("stages") or {}).keys(), key=lambda x: int(x) if x.isdigit() else 99):
            row = st["stages"][k]
            nm = STAGE_NAMES.get(int(k), "?") if k.isdigit() else "?"
            extra = []
            if row.get("approved"):
                extra.append("已审批")
            if row.get("status") == "awaiting_external":
                extra.append("任务书 %d 份（等外部执行）" % len(row.get("tasks") or []))
            if row.get("finished_at"):
                extra.append(str(row["finished_at"])[:16])
            lines.append("  %s 阶段%s %s%s" % (
                mark.get(row.get("status"), "[?]"), k, nm,
                ("  (" + " / ".join(extra) + ")") if extra else "",
            ))

    cost = s.get("cost") or {}
    if cost:
        lines.append("")
        lines.append("花费: ¥%s / ¥%s%s%s" % (
            cost.get("spent_yuan"), cost.get("limit_yuan"),
            ("（%.1f%%）" % (cost["ratio"] * 100)) if cost.get("ratio") is not None else "",
            "  ⚠ 已熔断暂停" if cost.get("paused") else "",
        ))
        # token 级熔断（hermes 下唯一有效的止烧闸门）：不显示就等于让用户盲调阈值。
        # 口径 = 最近一次 run 的累计（run = 一次 orchestrator.run()；--from N 重跑 = 新 run）。
        tl = cost.get("token_limit") or {}
        _eng = s.get("engine") or "?"
        if not tl.get("enabled"):
            lines.append("token 闸门: **未启用**（engine: %s 下金额阈值无效 → 本轮没有止烧闸门）"
                         % _eng)
        else:
            cap = cost.get("token_cap") or 0
            lines.append(
                "token 闸门: 已用 %s / %s%s（本 run #%s）· 单章预算 %s · 单请求 %s（只观测）" % (
                    cost.get("tokens_used", 0),
                    cap or "不限",
                    ("（%.1f%%）" % cost["token_pct"]) if cost.get("token_pct") is not None else "",
                    cost.get("tokens_run_id") or "-",
                    tl.get("chapter_max_tokens") or "不限",
                    tl.get("per_request_max_tokens") or "不限",
                ))
    if s.get("pending_approval"):
        lines.append("待人工确认的审批门: 阶段 %s" % ", ".join(str(x) for x in s["pending_approval"]))
    else:
        lines.append("待人工确认的审批门: 无")

    pr = s.get("progress") or {}
    lines.append("")
    lines.append("章节进度: 已完成 %s 章，失败 %s 章" % (pr.get("chapters_done", 0), pr.get("chapters_failed", 0)))
    lines.append("产物: 大纲%s（%s 字）· 正文 raw %s / checked %s / refined %s · Word %s 个" % (
        "有" if art.get("outline_exists") else "无", art.get("outline_chars"),
        art["chapters"].get("raw"), art["chapters"].get("checked"), art["chapters"].get("refined"),
        len(art.get("word") or []),
    ))
    mat, sett = s["materials"], s["setting"]
    lines.append("素材: 设定卡 %s 张 · 碎片 %s 条" % (mat.get("raw_cards"), mat.get("scraps")))
    if sett.get("exists"):
        lines.append("设定集: 条目 %s（人物 %s / 其他 %s）· world %s · 碎片 %s" % (
            sett.get("entries"), sett.get("characters", "?"), sett.get("non_character", "?"),
            sett.get("world"), sett.get("plot_fragments"),
        ))
    else:
        lines.append("设定集: 尚未生成（data/setting/setting.json 不存在）")

    lines.append("")
    lines.append("nf_api: %s（127.0.0.1:%s）" % ("运行中" if s["api"]["running"] else "未运行", s["api"]["port"]))
    return "\n".join(lines)


# ---------------------------------------------------------------- check
# load_template("xxx") 的调用点（用于反推"必需模板清单"）
_PROMPT_CALL_RE = re.compile(r"""load_template\(\s*["']([^"']+)["']""")


def _required_prompts(root: Path) -> tuple:
    """从 scripts/ 里 `load_template("x")` 的**调用点**反推必需模板清单。

    刻意扫代码而不是维护一份手写清单 —— 手写清单会在新增模板时漂移，
    而漂移的清单比没有清单更糟（本项目吃过"清单与实现不同步"的亏）。

    返回 `(必需清单, 可疑调用)`：
    - 必需清单 = 以 `.md` 结尾的调用（正常形态）；
    - 可疑调用 = **不带 `.md` 后缀**的 —— 那必然是 bug：`load_template` 拼的是
      `prompts/<原样名字>`，缺后缀就找不到文件。实测抓到过一例
      （`proofread.py` 写 `stage5_proofread`，导致用户在 GUI 里改的校对提示词
      **从未生效**，还被 except 吞成了静默降级）。

    跳过本文件自身：里面只有文档字符串里的示例（`"x"` / `"xxx"`），不该自扫。
    """
    names, suspect = set(), set()
    for py in (root / "scripts").rglob("*.py"):
        if "__pycache__" in py.parts or py.name == "nfctl.py":
            continue
        try:
            src = py.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for n in _PROMPT_CALL_RE.findall(src):
            (names if n.endswith(".md") else suspect).add(n)
    return names, suspect


def _check_prompts(root: Path) -> dict:
    """提示词模板体检。

    ## 为什么环境自检要管提示词

    模板可在 GUI 里随手改，而**改坏不会报错** —— 阶段照跑，只是产出变成废稿。
    能确定性判准的是"缺文件 / 空文件 / frontmatter 坏"这三种；
    改坏语义（写得前后矛盾、删掉关键约束）机器判不了，只能靠产物侧的
    退化检测（`verify_chapter`）兜。
    """
    try:
        import yaml as _yaml
        from utils.template_loader import FRONTMATTER_RE
    except Exception as e:                                    # noqa: BLE001
        return {"ok": False, "required": 0, "detail": "无法加载校验器: " + str(e)[:80]}

    pdir = root / "prompts"
    req_set, suspect = _required_prompts(root)
    req = sorted(req_set)
    if not req:
        return {"ok": False, "required": 0,
                "detail": "脚本里没扫到任何 load_template() 调用 —— 清单推导失败，检查 scripts/ 是否完整"}

    missing, empty, badfm = [], [], []
    for n in req:
        p = pdir / n
        if not p.exists():
            missing.append(n)
            continue
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            missing.append(n + "(不可读)")
            continue
        if not text.strip():
            empty.append(n)
            continue
        m = FRONTMATTER_RE.match(text)
        if m:
            try:
                _yaml.safe_load(m.group(1))
            except Exception:                                 # noqa: BLE001
                badfm.append(n)

    hist = pdir / "history"
    n_bak = len(list(hist.glob("*.md"))) if hist.is_dir() else 0

    problems = []
    if missing:
        problems.append("缺失 %d 个: %s" % (len(missing), "、".join(missing[:4])))
    if empty:
        problems.append("内容为空 %d 个: %s" % (len(empty), "、".join(empty[:4])))
    if badfm:
        problems.append("frontmatter 解析失败 %d 个: %s（会退回默认 meta，不致命但请检查）"
                        % (len(badfm), "、".join(badfm[:4])))
    if suspect:
        problems.append("**调用名缺 .md 后缀** %d 处: %s（load_template 会找不到文件，"
                        "该处会静默走兜底/报错 —— 修脚本里的调用名）"
                        % (len(suspect), "、".join(sorted(suspect)[:4])))
    ok = not (missing or empty or suspect)
    detail = ("%d 个必需模板全部就位 · prompts/history 备份 %d 份" % (len(req), n_bak)
              if ok else "；".join(problems)
              + "　恢复：GUI“提示词”页签选历史版本回滚，或 git checkout -- prompts/")
    return {"ok": ok, "required": len(req), "missing": missing, "empty": empty,
            "bad_frontmatter": badfm, "suspect_calls": sorted(suspect),
            "backups": n_bak, "detail": detail}


def collect_check(root: Path) -> dict:
    """环境自检：能不能跑、缺什么、有没有静默陷阱。"""
    res = {"root": str(root), "items": [], "blocking": [], "warnings": []}

    def add(name, ok, detail, blocking=False, warning=False):
        res["items"].append({"name": name, "ok": bool(ok), "detail": detail})
        if not ok:
            (res["blocking"] if blocking else res["warnings"]).append(name)

    # 执行形态（2026-10-12 形态感知）：先判源码态 / 安装态。安装态（工作区）无 .git/.venv
    # 是设计（跑在安装自带 runtime 上），此前与源码态共用同一条 venv 阻塞 → 对安装态恒假红，
    # 而假红会训练人忽略红灯 —— 用户口径：agent 分不清开发态和客户端，check 自己先把形态说清。
    installed = (not (root / ".git").exists()
                 and not (root / ".venv").exists()
                 and (root / "scripts" / "nf_api.py").exists())
    res["form"] = "installed" if installed else "source"
    add("执行形态", True,
        "安装态（工作区：无 .venv，跑在安装自带 runtime 上）" if installed
        else "源码态（开发克隆：依赖以 .venv 为真源）")

    # Python 解释器
    venv_py = root / ".venv" / "Scripts" / "python.exe"
    if installed:
        add("venv python", True,
            "安装态不建 venv（设计如此）——以“当前解释器 PyYAML 可用”为准")
    else:
        add("venv python", venv_py.exists(),
            str(venv_py) if venv_py.exists() else "缺失：%s" % venv_py, blocking=True)

    # 当前解释器（2026-10-06 试跑实锤）：裸 python 缺 PyYAML → orchestrator 开跑即崩，
    # 却被误诊成“.venv 缺依赖”，一天炸五次。守卫切不动 venv 时这里必须显式阻塞。
    if has_yaml():
        add("当前解释器", True, "%s（PyYAML 可用）" % sys.executable)
    else:
        add("当前解释器", False, missing_yaml_hint(root), blocking=True)
    # yaml 有、但不是项目 venv → 依赖可能只装了半套（跑得到 stage1、栽在 stage7）
    from utils.interp_guard import venv_python as _venv_python
    _vpy = _venv_python(root)
    if _vpy.exists() and has_yaml() and Path(sys.executable).resolve() != _vpy.resolve():
        add("解释器 = 项目 venv", False,
            "正在用 %s，项目 venv 是 %s（依赖以 venv 为准，建议改用 venv 运行）"
            % (sys.executable, _vpy), warning=True)

    # system.yaml（含重复键检测）
    sys_path = root / "config" / "system.yaml"
    sysconf = _read_yaml(sys_path, None)
    add("config/system.yaml", isinstance(sysconf, dict), "可解析" if isinstance(sysconf, dict) else "缺失或语法错误")
    dups = _find_duplicate_keys(sys_path)
    if dups:
        # 重复键 = 静默覆盖，按阻塞处理（配置看着对、实际不是）
        res["items"].append({
            "name": "YAML 重复键",
            "ok": False,
            "detail": "；".join("第 %s 行 %s" % (ln, k) for ln, k in dups) + "（后者会静默覆盖前者）",
        })
        res["blocking"].append("YAML 重复键")

    # project.yaml
    proj = _read_yaml(root / "config" / "project.yaml", {}) or {}
    book = proj.get("book") or {}
    name = book.get("name")
    add("书名已填写", name not in (None, "", "（待填写）"), "name=%r" % name, warning=True)

    # 提示词模板：可在 GUI 里随手改，而**改坏不会报错**（阶段照跑、产出变废稿）。
    # 缺文件/空文件按阻塞处理 —— 那必然产出不可用的结果，不如开跑前就拦。
    pr = _check_prompts(root)
    add("提示词模板完整", pr["ok"], pr["detail"], blocking=not pr["ok"])

    # API Key（只看有无）。engine=hermes 时 LLM 走 agent 子会话（订阅流量），
    # 直连 Key 根本不参与运行 → 空 Key 阻塞是假红（2026-10-12 安装态实测：hermes 工作区
    # 被这条恒拦成“有阻塞项不要开跑”）。direct 引擎照旧阻塞，语义不变。
    from utils.engine import resolve_engine, raw_engine, retired_engine_reason
    engine = resolve_engine(sysconf or {})
    # 已下线的引擎名（2026-11-29）：resolve_engine 会把它回落成 dsh，但那是内部口径 ——
    # 用户以为自己还在用 direct，界面却按 dsh 跑，一个字都不提示。自检在这里点名。
    _retired = retired_engine_reason(sysconf or {})
    if _retired:
        add("引擎取值有效", False,
            "config/system.yaml 写的是 engine=%s，该引擎已下线：%s。"
            "改回 dsh（或 self）即可。" % (raw_engine(sysconf or {}), _retired),
            blocking=True)
    else:
        add("引擎取值有效", True, "engine=%s" % engine)
    key_state, wanted = _env_key_state(root)
    key_detail = "；".join("%s=%s" % (k, "有" if v else "空") for k, v in key_state.items())
    if engine in ("hermes", "dsh"):
        add("API Key 已配置", True,
            "engine=%s：LLM 走 agent 执行层（订阅流量），直连 Key 不参与运行"
            "（.env 现状：%s）" % (engine, key_detail or "无声明"))
    elif wanted:
        add("API Key 已配置", bool(any(key_state.values())), key_detail, blocking=True)
    else:
        add("API Key 已配置", False, "config/system.yaml 未声明 api_key_env", warning=True)

    # 引擎可执行文件（2026-11-17）：engine: dsh 时“dsh 在不在”是能不能开跑的前置；
    # 别的引擎下它只是“备选引擎可用性”信息 —— 但也要说，别让用户切过去才发现没装。
    try:
        from utils.dsh_client import dsh_available, headless_patch_guard
        dsh_ok, dsh_why = dsh_available(((sysconf or {}).get("dsh") or {}).get("bin"))
        if engine == "dsh":
            add("DSH 可用（engine: dsh）", dsh_ok, dsh_why, blocking=not dsh_ok)
        else:
            add("DSH 可用（备选引擎）", dsh_ok, dsh_why, warning=True)
        # 2026-11-20 事故后加的护栏：headless 补丁层一旦被打开成“吃桌面登录态”，
        # 墨坊每次调用都会打作者官方账户（实测 27 次 ¥0.13）。这条必须常驻体检。
        # 默认 profile 是 desktop（不动 headless），所以只有真用 headless 时才是阻塞项。
        _prof = str(((sysconf or {}).get("dsh") or {}).get("profile") or "desktop")
        _pg_ok, _pg_why = headless_patch_guard()
        if _prof == "headless":
            add("DSH headless 未劫持登录态", _pg_ok, _pg_why, blocking=not _pg_ok)
        elif not _pg_ok:
            add("DSH headless 补丁层有改动（当前不用它）", False, _pg_why, warning=True)
    except Exception as e:                                  # noqa: BLE001
        add("DSH 可用（备选引擎）", False, "自检失败：%s: %s" % (type(e).__name__, str(e)[:120]),
            warning=True)

    # 许可协议（2026-11-18）：未确认时**任何**模型调用都会被拦下 —— 这条必须
    # 出现在体检里，否则用户会把它读成“引擎坏了 / Key 没配好”。
    try:
        from utils import license as _lic
        _lic_ok, _lic_why = _lic.self_check()
        add("许可协议已确认", _lic_ok, _lic_why, blocking=False, warning=not _lic_ok)
    except Exception as e:                                  # noqa: BLE001
        add("许可协议已确认", False, "自检失败：%s: %s" % (type(e).__name__, str(e)[:120]),
            warning=True)

    # 素材
    cards = _count_files(root / "materials" / "raw")
    scraps = _count_files(root / "materials" / "original_scraps")
    add("素材非空", cards + scraps > 0, "materials/raw %s 张 · original_scraps %s 条" % (cards, scraps), warning=True)

    # 事实依据（materials/facts/，2026-12-02）
    # 为什么要在体检里报一行：这个目录**不是必需的**（没有也能写书），
    # 但它是一层“防止乱写”的保底。作者不看体检就永远不知道有这么个东西 ——
    # 那等于功能做了没人用。这里只报数量，不判好坏、不给红。
    try:
        from utils import facts as _facts
        _f = _facts.scan(root)
        if _f:
            _n = len(_f)
            _chars = sum(x.get("chars") or 0 for x in _f)
            _notes = []
            for x in _f:
                if x.get("error"):
                    _notes.append("%s 读不出来" % x["name"])
                elif x.get("truncated"):
                    _notes.append("%s 超长会截断" % x["name"])
            add("事实依据", True,
                "materials/facts %d 份 · %d 字%s"
                % (_n, _chars, ("（" + "；".join(_notes[:3]) + "）") if _notes else ""),
                warning=bool(_notes))
        else:
            add("事实依据", True,
                "materials/facts 还没有（可选：放年代/行业/地理这类常识，写作时会带进去）",
                warning=False)
    except Exception as e:                                  # noqa: BLE001
        add("事实依据", True, "跳过（%s: %s）" % (type(e).__name__, str(e)[:80]),
            warning=False)

    # 关键配置键有没有缺（2026-11-28，作者问卷 C2=B：缺失不再静默兼容）
    # 为什么这条必须在体检里：真机对账发现老工作区缺 46 个出厂键，缺的那些里
    # `dsh.text_writing` / `gates.segment_approval` 都是“功能做了但用不上”——
    # 代码读不到就回落到默认值，全程没有任何提示。作者只能靠"感觉不对劲"发现。
    try:
        from utils import config_keys as _ck
        _miss = _ck.critical_missing(root)
        if _miss:
            _names = "、".join(m["key"].split(".")[-1] for m in _miss[:4])
            add("关键配置键齐全", False,
                "缺 %d 个关键键（%s%s）—— 缺失会让对应功能静默不生效。"
                "跑 `python scripts/migrate_config_keys.py --yes` 补齐"
                % (len(_miss), _names, " 等" if len(_miss) > 4 else ""),
                blocking=False, warning=True)
        else:
            add("关键配置键齐全", True, "止烧/分段审批/纯文本写作等关键键都在")
    except Exception as e:                                  # noqa: BLE001
        add("关键配置键齐全", False, "自检失败：%s: %s" % (type(e).__name__, str(e)[:120]),
            warning=True)

    # 判定引擎口径表 vs 写作要用的字数区间（2026-11-29 改判据）
    #
    # 历史：2026-11-28 这里比的是“口径表 vs **出厂**表”，报“J01 5000→4000”。
    # 那个判据在问卷 S2=A（“用户设定的是多少就是多少”）之后是**错的**：
    # 作者把 target_words 设成 7000-12000 是他的创作决定，口径表跟着它才是对的，
    # 跟“出厂 4000-7200 不一样”本身不是问题。按旧判据，作者一对齐就报红，永远消不掉。
    #
    # 现在只问一件事：**判定页那套尺，和写作/合格门那套尺，是不是同一个数**。
    # J08 这类“出厂新增的判据”仍单独报（那是登记缺口，不是数值分裂）。
    try:
        from utils.judge import caliber as _cal
        _cp = root / "data" / "judge" / "caliber.json"
        if _cp.exists():
            import json as _json
            _doc = _json.loads(_cp.read_text(encoding="utf-8"))
            _vals = _cal.values(_doc)
            _tw = ((sysconf or {}).get("chapter") or {}).get("target_words") or []
            _tw = [int(x) for x in _tw[:2]] if len(_tw) >= 2 else []
            _split = []
            if _tw and _vals.get("J01") is not None and int(_vals["J01"]) != _tw[0]:
                _split.append("J01 判定=%s / 写作下限=%s" % (_vals["J01"], _tw[0]))
            if _tw and _vals.get("J02") is not None and int(_vals["J02"]) != _tw[1]:
                _split.append("J02 判定=%s / 写作上限=%s" % (_vals["J02"], _tw[1]))
            # 出厂新增而口径表还没有的判据（登记缺口，另说）
            _need = _cal.needs_upgrade(_doc)
            _missing = _need.get("missing") or []
            if _split:
                add("判定口径与写作区间同源", False,
                    "同一章会被判出两个结论：" + "；".join(_split)
                    + "。在“判定 → 改标准”里改，或调“设置 → 单章字数”（两者现在会互相同步）",
                    blocking=False, warning=True)
            elif _missing:
                add("判定口径与写作区间同源", True,
                    "字数区间一致（%d-%d）；另有 %d 条出厂新判据未登记（%s），"
                    "补登记用 POST /judge/caliber/upgrade"
                    % (_tw[0], _tw[1], len(_missing), "、".join(_missing[:4])),
                    warning=True)
            else:
                add("判定口径与写作区间同源", True, "字数区间一致（%d-%d）" % tuple(_tw)
                    if _tw else "字数区间一致")
        else:
            add("判定口径与写作区间同源", True, "口径表还没生成（首次判定时按出厂建）")
    except Exception as e:                                  # noqa: BLE001
        add("判定口径与写作区间同源", False,
            "自检失败：%s: %s" % (type(e).__name__, str(e)[:120]), warning=True)

    # GUI 文案标点（2026-11-02）：直角引号“”‘’在 console/src 一律不许出现
    # （作者第 5 条：中文引号是“”‘’）。放进 check 是为了**几秒内抓到** ——
    # 全量测试要 5 分钟，而我连续四次把它写进 Vue 文件、每次都要等全量才发现。
    _bad_punct = []
    try:
        _BAD = "\u300c\u300d\u300e\u300f"
        # 全仓扫（2026-11-02 作者口径：直角引号不该出现在任何地方）。
        # **只扫 git 索引**（--cached --others --exclude-standard）：它天然跳过
        # config/history、data/、node_modules/dist，扫的正是"我写进源码的字"。
        #
        # 2026-11-28 修假红（安装态实测 6 个文件报红，全在 config/ 的 YAML 注释与
        # config/history 备份里）：原来这里有一条"安装态退回按目录扫"的兜底，
        # 会把用户工作区的 config/**（含历史备份）当源码扫 —— 那些字用户**根本看不到**
        # （GUI 读的是 PyYAML 解析后的字段值，不是注释原文），于是安装版每次 check 都带
        # 一条阻塞红，而它指向的东西改不改都不影响任何人。兜底已删：
        # 安装态没有源码可扫，这条就该报"不适用"，不该拿用户数据凑数。
        _cand = []
        _scan_note = ""
        try:
            import subprocess as _sp
            # 必须带 -o --exclude-standard：只扫已跟踪文件的话，**新写的文件是盲区**
            # （2026-11-02 实测：我在新文件里写了直角引号，check 说零命中）。
            _out = _sp.run(["git", "-c", "core.quotepath=false",
                            "ls-files", "-z", "--cached", "--others",
                            "--exclude-standard"],
                           cwd=str(root), capture_output=True, timeout=20)
            if _out.returncode == 0:
                _cand = [root / x for x in
                         _out.stdout.decode("utf-8", "replace").split("\0") if x]
            else:
                _scan_note = "git 索引读取失败（%s），本项不适用" % _out.returncode
        except Exception as _e:                                # noqa: BLE001
            _scan_note = "无 git 索引（安装态无源码），本项不适用：%s" % type(_e).__name__
        if not _cand and not _scan_note:
            _scan_note = "git 索引为空，本项不适用"
        for _p in _cand:
            if not _p.is_file() or _p.suffix.lower() in (
                    ".png", ".jpg", ".ico", ".docx", ".dotx", ".pdf", ".lock"):
                continue
            try:
                _t = _p.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue
            if any(c in _t for c in _BAD):
                try:
                    _bad_punct.append(str(_p.relative_to(root)))
                except ValueError:
                    _bad_punct.append(_p.name)
    except Exception as _e:                              # noqa: BLE001
        _scan_note = "扫描异常（%s），本项不适用：%s" % (type(_e).__name__, str(_e)[:80])
    add("直角引号", not _bad_punct,
        (_scan_note or "全仓零命中") if not _bad_punct else
        "%d 个文件里有直角引号（应改中文双引号）：%s"
        % (len(_bad_punct), "、".join(_bad_punct[:5])), blocking=True)

    # 界面文案（2026-11-20）：工具 2026-11-05 就写好了，但**没有任何门跑它** ——
    # 于是界面上印着 electron-updater / engine=direct / sandbox_review.py 的时候，
    # 它照样报“0 命中”，作者看到的“全绿”是假的。接进体检才算有回归保护。
    # 黑话命中 = 阻塞；内部路径 = 提醒（数量每次都报，不许静默消失）。
    #
    # 2026-11-28 修假红+假绿（安装态实测）：安装态工作区没有 console/src，
    # 扫描恒 0 条 → ①“无黑话”假绿；②NECESSARY 26 条全判过期假红。
    # 源码不在就把两项都报成“不适用”，绝不拿空集下结论。
    try:
        import ui_copy_audit as _uca
        if not _uca.source_available(root):
            add("界面文案无黑话", True,
                "本项不适用：安装态没有 console/src（界面是打包好的 dist）", warning=True)
            add("界面文案里的内部路径", True,
                "本项不适用：安装态没有 console/src", warning=True)
        else:
            _rows, _hits, _allowed, _debt, _nec, _stale = _uca.scan(root)
            _ex = "、".join("%s:%d [%s]" % (h[0], h[1], h[2]) for h in _hits[:3])
            add("界面文案无黑话", not _hits,
                "扫描 %d 条可见文案，命中 0 条" % len(_rows) if not _hits
                else "命中 %d 条：%s%s" % (len(_hits), _ex,
                                           "…" if len(_hits) > 3 else ""),
                blocking=True)
            add("界面文案里的内部路径", not (_debt or _stale),
                ("债务 0 条；另有必要坐标 %d 处已登记（理由见 ui_copy_audit.NECESSARY）" % _nec)
                if not (_debt or _stale) else
                ("债务 %d 条（不阻塞）；必要坐标 %d 处%s"
                 % (len(_debt), _nec,
                    "；白名单过期 %d 条（文案改过没删条目，要清）" % len(_stale) if _stale else "")),
                warning=True)
    except Exception as _e:                             # noqa: BLE001
        add("界面文案无黑话", False,
            "自检失败：%s: %s" % (type(_e).__name__, str(_e)[:120]), warning=True)

    # 测试脚本能不能编译（2026-11-20 血账）
    # e2e **不在** `nfctl test` 范围里（会长期潜伏红）。于是 e2e 脚本自身的语法错误
    # 也没有任何门抓得住 —— 实测：我改完 e2e 里的一条断言、引号写坏，仍然宣称
    # "9 套 e2e 全过"，直到下一轮真跑才发现整份脚本 import 就 SyntaxError。
    # 编译检查是 0.2 秒的事，把"脚本本身坏掉"和"断言失败"分开。
    _bad_syntax = []
    _pyc = None
    try:
        import py_compile as _pyc
    except Exception:                                    # noqa: BLE001
        _pyc = None
    if _pyc is not None:
        for _p in sorted((root / "tests").rglob("*.py")):
            if "__pycache__" in _p.parts:
                continue
            try:
                _pyc.compile(str(_p), cfile=str(_p) + ".chk", doraise=True)
            except Exception as _e:                      # noqa: BLE001
                _bad_syntax.append("%s: %s" % (_p.name, str(_e)[:120]))
            finally:
                try:
                    Path(str(_p) + ".chk").unlink()
                except OSError:
                    pass
    add("测试脚本可编译", not _bad_syntax,
        "tests/ 全部可编译" if not _bad_syntax else
        "；".join(_bad_syntax[:3]), blocking=True)

    # 端口
    running = _api_running()
    add("nf_api 端口 %s" % API_PORT, True,
        "已在监听" if running else "未监听（CLI 类操作不需要它；GUI/流式才需要）")

    # gates 关键开关（默认关的破坏性动作，列出来以免误以为会自动跑）
    gates = (sysconf or {}).get("gates") or {}
    res["gates"] = {
        "agent_mode": gates.get("agent_mode"),
        "require_approval": gates.get("require_approval"),
        "material_autonomy": gates.get("material_autonomy"),
        "auto_rewrite": gates.get("auto_rewrite"),
        "setting_refine_auto": gates.get("setting_refine_auto"),
        "auto_refine": gates.get("auto_refine"),
        "review_after_stage4": gates.get("review_after_stage4"),
        "proofread_after_polish": gates.get("proofread_after_polish"),
    }
    return res


def render_check(c: dict) -> str:
    lines = ["环境自检 · %s" % c["root"], ""]
    for it in c["items"]:
        lines.append("  %s %s: %s" % ("[ok]" if it["ok"] else "[!!]", it["name"], it["detail"]))
    lines.append("")
    g = c.get("gates") or {}
    lines.append("gates: agent_mode=%s · require_approval=%s · material_autonomy=%s · auto_rewrite=%s · setting_refine_auto=%s · auto_refine=%s" % (
        g.get("agent_mode"), g.get("require_approval"), g.get("material_autonomy"),
        g.get("auto_rewrite"), g.get("setting_refine_auto"), g.get("auto_refine"),
    ))
    lines.append("阻塞项: %s" % (", ".join(c["blocking"]) if c["blocking"] else "无"))
    lines.append("提醒项: %s" % (", ".join(c["warnings"]) if c["warnings"] else "无"))
    if c["blocking"]:
        lines.append("→ 有阻塞项时不要开跑；先按上面 detail 修掉。")
    return "\n".join(lines)


# ---------------------------------------------------------------- doctor
def collect_doctor(root: Path) -> dict:
    """数据一致性自检：产物完整性、章节文件一致性、成本记录完整性。

    与 check 的区别：check 查“能不能跑”（环境），doctor 查“数据对不对”（产物）。
    """
    res = {"root": str(root), "items": [], "blocking": [], "warnings": []}

    def add(name, ok, detail, blocking=False, warning=False):
        res["items"].append({"name": name, "ok": bool(ok), "detail": detail})
        if not ok:
            (res["blocking"] if blocking else res["warnings"]).append(name)

    # 章节文件一致性
    chapters_dir = root / "data" / "chapters"
    raw_dir = chapters_dir / "raw"
    checked_dir = chapters_dir / "checked"
    refined_dir = chapters_dir / "refined"

    raw_files = sorted([f.name for f in raw_dir.glob("*.md")]) if raw_dir.is_dir() else []
    checked_files = sorted([f.name for f in checked_dir.glob("*.md")]) if checked_dir.is_dir() else []
    refined_files = sorted([f.name for f in refined_dir.glob("*.md")]) if refined_dir.is_dir() else []

    # 阶段4 完成 → raw 应有文件
    progress_file = root / "data" / "state" / "progress.json"
    stage4_done = False
    stage5_done = False
    stage6_done = False
    if progress_file.exists():
        try:
            prog = json.loads(progress_file.read_text(encoding="utf-8"))
            stages = prog.get("stages") or {}
            stage4_done = (stages.get("4") or {}).get("status") == "done"
            stage5_done = (stages.get("5") or {}).get("status") == "done"
            stage6_done = (stages.get("6") or {}).get("status") == "done"
        except Exception:
            pass

    if stage4_done:
        add("raw 章节文件", len(raw_files) > 0,
            "%d 个文件" % len(raw_files) if raw_files else "阶段4已完成但 raw/ 为空",
            blocking=not raw_files)
    if stage5_done:
        add("checked 章节文件", len(checked_files) >= len(raw_files),
            "raw %d / checked %d" % (len(raw_files), len(checked_files)),
            blocking=len(checked_files) < len(raw_files))
    if stage6_done:
        add("refined 章节文件", len(refined_files) >= len(raw_files),
            "raw %d / refined %d" % (len(raw_files), len(refined_files)),
            blocking=len(refined_files) < len(raw_files))

    # 孤儿文件：在 raw/checked/refined 里但不在另一个里
    raw_set = set(raw_files)
    checked_set = set(checked_files)
    refined_set = set(refined_files)
    orphans_raw = raw_set - checked_set
    orphans_checked = checked_set - raw_set
    if stage5_done and (orphans_raw or orphans_checked):
        add("raw/checked 一致性", False,
            "仅在 raw: %s；仅在 checked: %s" % (
                ", ".join(sorted(orphans_raw)[:3]) or "无",
                ", ".join(sorted(orphans_checked)[:3]) or "无"),
            warning=True)

    # 大纲文件
    outline = root / "data" / "outline" / "global.md"
    add("全局大纲", outline.exists(),
        "%d 字" % len(outline.read_text(encoding="utf-8", errors="replace")) if outline.exists() else "不存在",
        blocking=not outline.exists())

    outline_chapters_dir = root / "data" / "outline" / "chapters"
    outline_chapters = sorted([f.name for f in outline_chapters_dir.glob("*.md")]) if outline_chapters_dir.is_dir() else []
    add("逐章大纲", len(outline_chapters) > 0,
        "%d 个文件" % len(outline_chapters) if outline_chapters else "不存在（阶段3 未跑）")

    # 成本记录一致性
    db_path = root / "logs" / "runs.db"
    if db_path.exists():
        try:
            import sqlite3
            conn = sqlite3.connect(db_path)
            # runs 表：不应有 status='running' 的脏行
            dirty_runs = conn.execute(
                "SELECT id, started_at, finished_at FROM runs WHERE status='running'"
            ).fetchall()
            add("runs 脏行", len(dirty_runs) == 0,
                "%d 条 running 脏行（应始终为 0）" % len(dirty_runs),
                blocking=len(dirty_runs) > 0)
            # cost_log 表：不应有负数 cost
            neg_cost = conn.execute(
                "SELECT COUNT(*) FROM cost_log WHERE cost_yuan < 0"
            ).fetchone()[0]
            add("cost_log 负数", neg_cost == 0,
                "%d 条负数记录" % neg_cost,
                blocking=neg_cost > 0)
            # chapter_log 表：不应有 error 非空但 status='ok' 的矛盾行
            bad_ch = conn.execute(
                "SELECT COUNT(*) FROM chapter_log WHERE status='ok' AND error IS NOT NULL AND error != ''"
            ).fetchone()[0]
            add("chapter_log 矛盾行", bad_ch == 0,
                "%d 条 status=ok 但 error 非空" % bad_ch,
                warning=True)
            conn.close()
        except Exception as e:
            add("数据库检查", False, "%s: %s" % (type(e).__name__, e), warning=True)

    # hermes 在不在 PATH（Agent 模式派发依赖）
    import shutil
    hermes_path = shutil.which("hermes")
    add("hermes in PATH", hermes_path is not None,
        hermes_path if hermes_path else "未找到（Agent 模式派发将失败）",
        warning=hermes_path is None)

    # 孤儿文件检测：data/ 下不该存在的文件
    allowed_patterns = {
        "data/chapters": ["*.md"],
        "data/outline": ["*.md", "*.json"],
        "data/setting": ["*.json", "*.md"],
        "data/state": ["*.json", "*.jsonl", "*.log", "*.lock"],   # *.lock = 跨进程运行锁（utils/run_lock）
        "data/summaries": ["*.md"],
    }
    orphans = []
    for subdir, patterns in allowed_patterns.items():
        d = root / subdir
        if not d.is_dir():
            continue
        for f in d.iterdir():
            if f.is_file() and not any(f.match(p) for p in patterns):
                orphans.append(str(f.relative_to(root)))
    add("孤儿文件", len(orphans) == 0,
        "%d 个不在预期模式的文件" % len(orphans) if orphans else "无",
        warning=True)
    if orphans:
        res["orphan_files"] = orphans[:10]

    return res


def render_doctor(d: dict) -> str:
    lines = ["数据一致性自检 · %s" % d["root"], ""]
    for it in d["items"]:
        lines.append("  %s %s: %s" % ("[ok]" if it["ok"] else "[!!]", it["name"], it["detail"]))
    lines.append("")
    lines.append("阻塞项: %s" % (", ".join(d["blocking"]) if d["blocking"] else "无"))
    lines.append("提醒项: %s" % (", ".join(d["warnings"]) if d["warnings"] else "无"))
    if d["blocking"]:
        lines.append("→ 数据有问题，先修再跑。")
    else:
        lines.append("→ 数据一致性 OK。")
    return "\n".join(lines)


# ---------------------------------------------------------------- 病灶词（⑦）
def collect_cliche(root: Path, chapter=None, file=None, wordlist=None) -> dict:
    """病灶词扫描（2026-10-27 集成自 SP-1024 成书提炼工具箱；零 token、只读）。

    口径与 `utils/cliche_scan` 一份实现：词表优先级 = 显式路径 >
    `quality.cliche_wordlist` > 内置 20 条；章节按 refined > checked > raw 取。
    """
    from utils.cliche_scan import scan_chapter, scan_text
    if file:
        p = Path(file)
        if not p.is_absolute():
            p = root / file
        rep = scan_text(p.read_text(encoding="utf-8"), wordlist, root=str(root))
        rep["file"] = str(p)
        return rep
    if chapter:
        return scan_chapter(int(chapter), root=root, wordlist_path=wordlist)
    stems = set()
    for rel in ("data/chapters/refined", "data/chapters/checked", "data/chapters/raw"):
        d = root / rel
        if d.is_dir():
            stems.update(int(f.stem) for f in d.glob("*.md") if f.stem.isdigit())
    reps = []
    for n in sorted(stems):
        try:
            rep = scan_chapter(n, root=root, wordlist_path=wordlist)
            rep["chapter"] = n
            reps.append(rep)
        except Exception as e:                                 # noqa: BLE001
            reps.append({"chapter": n, "error": "%s: %s" % (type(e).__name__, e)})

    # AI 腔**篇章层**趋势（2026-12-07）：这是另一件事，别和病灶词混成一个数。
    # 病灶词查“某些词用多了”；篇章层查“冒号/数字这类说话习惯”。
    # 挂在这里是因为作者只会跑一条命令 —— 让他再记一条“还有个腔调趋势”不现实。
    density_trend = None
    try:
        density_trend = _ai_voice_trend(root, sorted(stems))
    except Exception as e:                                     # noqa: BLE001
        density_trend = {"worsening": None, "window": 3, "chapters": [],
                         "counts": [], "text": "篇章层趋势算不了（%s: %s）"
                                               % (type(e).__name__, str(e)[:80])}

    return {"chapters": reps,
            "total_hits": sum(int(r.get("总命中次数") or 0) for r in reps),
            "ai_voice_trend": density_trend}


def _ai_voice_trend(root: Path, stems):
    """逐章算 `ai_voice.scan_density`，再喂给 `trend()`。

    取稿优先级与病灶词一致：refined > checked > raw —— 但**只取一层**
    （同一章三层都在时，拿最晚那层；混着取会把同一章算两遍，趋势就假了）。
    """
    from utils.ai_voice import scan_density, trend as _trend
    scans, chapters = [], []
    for n in stems:
        text = None
        for rel in ("data/chapters/refined", "data/chapters/checked", "data/chapters/raw"):
            p = root / rel / ("%02d.md" % n)
            if p.is_file():
                text = p.read_text(encoding="utf-8", errors="replace")
                break
        if text is None:
            continue
        scans.append(scan_density(text))
        chapters.append(n)
    return _trend(scans, chapters)


def render_cliche(d: dict) -> str:
    if "chapters" not in d:
        from utils.cliche_scan import format_report
        return format_report(d)
    lines = ["病灶词扫描：%d 章，命中 %d 次（零 token，只报不拦）"
             % (len(d["chapters"]), d["total_hits"])]
    # “你用的是哪张词表”必须在输出里，不然改完界面词表却看不出生效没有（B1）。
    src = next((r.get("wordlist_source") for r in d["chapters"] if r.get("wordlist_source")), "")
    if src:
        label = {"gui": "界面词表 data/wordlists/cliche.txt", "config": "配置文件指定的词表",
                 "builtin": "内置 20 条", "explicit": "命令行指定的词表"}.get(src, src)
        lines.append("  词表：%s" % label)
    warn = next((r.get("wordlist_warning") for r in d["chapters"] if r.get("wordlist_warning")), "")
    if warn:
        lines.append("  ⚠ %s" % warn)
    for r in d["chapters"]:
        if r.get("error"):
            lines.append("  第%s章：%s" % (r.get("chapter"), r["error"]))
            continue
        top = "、".join("%s×%d" % (w, c) for w, c in (r.get("排行") or [])[:5]) or "（无命中）"
        lines.append("  第%-3s %4d 次 · %5s/千字 · %s"
                     % (r.get("chapter"), r.get("总命中次数", 0),
                        r.get("平均密度每千字", 0), top))
    if not d["chapters"]:
        lines.append("  （没有章节产物：先跑阶段 4）")

    # AI 腔篇章层趋势（2026-12-07）：与病灶词**分开一段**，不让两个数混成一个。
    # 它进的是“需人工抽样”的提示，不是合格门 —— 与项目既有纪律一致。
    tr = d.get("ai_voice_trend") or {}
    if tr:
        lines.append("")
        lines.append("AI 腔趋势（篇章层：冒号 / 数字这类说话习惯）")
        if tr.get("chapters"):
            pairs = " → ".join("第%s章 %s 条" % (c, n)
                               for c, n in zip(tr.get("chapters") or [],
                                               tr.get("counts") or []))
            lines.append("  最近 %d 章命中：%s" % (len(tr.get("chapters") or []), pairs))
        flag = {True: "⚠ 在恶化", False: "· 没恶化", None: "· 判不了"}.get(
            tr.get("worsening"), "·")
        lines.append("  %s %s" % (flag, tr.get("text") or ""))
    return "\n".join(lines)


# ---------------------------------------------------------------- reconcile
def render_reconcile(d: dict) -> str:
    """索引与实物对账的人读摘要（与 `scripts/index_reconcile.py` 同一份数据）。"""
    posts = (d.get("actual") or {}).get("posts") or {}
    lines = ["索引与实物对账：%s" % {
        "mismatch": "不一致（以实物为准）",
        "consistent": "一致",
        "no_meta": "没有登记表，无需对账",
    }.get(d.get("verdict"), d.get("verdict"))]
    if posts:
        lines.append("  实物：%s · 日期 %s 个"
                     % (" · ".join("%s %d 篇" % (k, v) for k, v in posts.items()),
                        (d.get("actual") or {}).get("dates_total", 0)))
    for m in d.get("meta_files") or []:
        lines.append("  [%s] %s" % ("差异" if not m.get("consistent") else "OK  ", m.get("path")))
        for issue in m.get("issues") or []:
            lines.append("    - " + issue)
    if d.get("verdict") == "mismatch":
        lines.append("  提示：管线读素材扫的是文件系统，登记表不参与生产 —— "
                     "别按索引的数字判断素材齐没齐。")
    for w in d.get("warnings") or []:
        lines.append("  [WARN] " + w)
    return "\n".join(lines)


# ---------------------------------------------------------------- homogeneity
def collect_homogeneity(root: Path) -> dict:
    """汇总 stage4/stage6 落盘的同质化报告（只读，零 token）。

    读取口径与 GUI 端点共用 `utils.homogeneity.collect_reports` —— 一处实现，
    两处展示，避免"命令行说无异常、界面说有 3 项"这类分裂。
    """
    from utils.homogeneity import collect_reports
    return collect_reports(root)


def render_homogeneity(d: dict) -> str:
    lines = []
    if not d["chapters"]:
        lines.append("同质化报告：暂无。")
        lines.append("  跑过 stage4 之后每章自动生成（%s）。" % d["dir"])
        lines.append("  也可单独测一章：python scripts/utils/homogeneity.py <章节.md> --names 角色1,角色2")
        return "\n".join(lines)
    lines.append("同质化报告：%d 章，%d 项待看（零 token，只报不拦）"
                 % (len(d["chapters"]), d["findings"]))
    for c in d["chapters"]:
        if c.get("error"):
            lines.append("  %-6s 解析失败" % c["chapter"])
            continue
        if not c.get("enabled"):
            flag = "样本不足，跳过"
        elif c["findings"]:
            flag = "、".join((f.get("code") if isinstance(f, dict) else str(f))
                            for f in c["findings"])
        else:
            flag = "无异常"
        lines.append("  %-6s %5d 字  %s" % (c["chapter"], c.get("chars", 0), flag))
    if d["findings"]:
        lines.append("→ 这些是确定性指标的告警，不是判废；改不改由人定。")
    return "\n".join(lines)


# ---------------------------------------------------------------- serve
def start_serve(root: Path, port: int = 8766):
    """启动本地调试看板（零依赖，类似方寸的 tegula serve）。

    提供：
    - GET /          → HTML 调试面板
    - GET /api/status → JSON 全景
    - GET /api/check  → JSON 环境自检
    - GET /api/doctor → JSON 数据一致性自检
    - GET /api/logs   → 最近 N 行日志
    """
    import http.server
    
    class DebugHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass  # 静默

        def _send_json(self, data, status=200):
            body = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _send_html(self, html, status=200):
            body = html.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/" or self.path == "/index.html":
                self._send_html(self._render_dashboard())
            elif self.path == "/api/status":
                self._send_json(collect_status(root))
            elif self.path == "/api/check":
                self._send_json(collect_check(root))
            elif self.path == "/api/doctor":
                self._send_json(collect_doctor(root))
            elif self.path == "/api/logs":
                self._send_json(self._get_logs())
            else:
                self._send_json({"error": "not found"}, 404)

        def _get_logs(self):
            log_file = root / "logs" / "nf_api_child.log"
            if not log_file.exists():
                return {"lines": [], "total": 0}
            try:
                lines = log_file.read_text(encoding="utf-8", errors="replace").splitlines()
                return {"lines": lines[-100:], "total": len(lines)}
            except Exception as e:
                return {"error": str(e)}

        def _render_dashboard(self):
            s = collect_status(root)
            c = collect_check(root)
            d = collect_doctor(root)

            def badge(ok):
                return '<span style="color:green">OK</span>' if ok else '<span style="color:red">FAIL</span>'

            html = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>绒花墨坊调试面板</title>
<style>
body{font-family:system-ui,sans-serif;max-width:900px;margin:20px auto;padding:0 16px;background:#1a1a2e;color:#eee}
h1{color:#e94560}h2{color:#0f3460;margin-top:24px}
table{width:100%;border-collapse:collapse;margin:8px 0}
td,th{padding:6px 8px;border:1px solid #333;text-align:left}
th{background:#16213e}tr:nth-child(even){background:#0f3460}
.ok{color:green}.bad{color:red}.warn{color:orange}
a{color:#e94560}
</style></head><body>
<h1>绒花墨坊调试面板</h1>
<p>项目根: %(root)s</p>

<h2>环境自检</h2>
<table><tr><th>项</th><th>状态</th><th>详情</th></tr>
%(check_rows)s</table>

<h2>数据一致性</h2>
<table><tr><th>项</th><th>状态</th><th>详情</th></tr>
%(doctor_rows)s</table>

<h2>状态概览</h2>
<table>
<tr><th>书名</th><td>%(name)s</td></tr>
<tr><th>当前阶段</th><td>%(stage)s · %(stage_name)s</td></tr>
<tr><th>花费</th><td>¥%(spent)s / ¥%(limit)s（%(ratio)s%%）</td></tr>
<tr><th>章节</th><td>完成 %(chapters_done)s 章，失败 %(chapters_failed)s 章</td></tr>
<tr><th>产物</th><td>大纲 %(outline_chars)s 字 · raw %(raw)s / checked %(checked)s / refined %(refined)s</td></tr>
</table>

<h2>最近日志</h2>
<pre id="logs" style="background:#0f3460;padding:8px;max-height:300px;overflow:auto;font-size:12px">%(logs)s</pre>
<p><a href="/api/status">JSON Status</a> · <a href="/api/check">JSON Check</a> · <a href="/api/doctor">JSON Doctor</a></p>
</body></html>""" % {
                "root": s["root"],
                "check_rows": "".join(
                    '<tr><td>%s</td><td>%s</td><td>%s</td></tr>' % (
                        it["name"], badge(it["ok"]), it["detail"]
                    ) for it in c["items"]
                ),
                "doctor_rows": "".join(
                    '<tr><td>%s</td><td>%s</td><td>%s</td></tr>' % (
                        it["name"], badge(it["ok"]), it["detail"]
                    ) for it in d["items"]
                ),
                "name": s["project"].get("name") or "(未命名)",
                "stage": s["stage"].get("current", "?"),
                "stage_name": s["stage"].get("name", "?"),
                "spent": s.get("cost", {}).get("spent_yuan", 0),
                "limit": s.get("cost", {}).get("limit_yuan", 0),
                "ratio": (s.get("cost", {}).get("ratio") or 0) * 100,
                "chapters_done": s.get("progress", {}).get("chapters_done", 0),
                "chapters_failed": s.get("progress", {}).get("chapters_failed", 0),
                "outline_chars": s.get("artifacts", {}).get("outline_chars", 0),
                "raw": s.get("artifacts", {}).get("chapters", {}).get("raw", 0),
                "checked": s.get("artifacts", {}).get("chapters", {}).get("checked", 0),
                "refined": s.get("artifacts", {}).get("chapters", {}).get("refined", 0),
                "logs": "\n".join(self._get_logs().get("lines", [])),
            }
            return html

    server = http.server.HTTPServer(("127.0.0.1", port), DebugHandler)
    print("绒花墨坊调试面板: http://127.0.0.1:%d" % port)
    print("  /           → HTML 调试面板")
    print("  /api/status → JSON 全景")
    print("  /api/check  → JSON 环境自检")
    print("  /api/doctor → JSON 数据一致性自检")
    print("  /api/logs   → 最近 100 行日志")
    print("Ctrl+C 停止")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")
        server.server_close()


# ---------------------------------------------------------------- test
# 退出码不可靠的测试（main() 不返回非零 / 靠打印文本报告结果）：
# 运行器解析 stdout 里的 FAIL 标记兜底。
NO_EXITCODE_TESTS = {"test_thinking_compat.py"}
# 默认会发起真实 LLM 调用的测试：统一强制 --offline，防测试运行器烧 token。
FORCE_OFFLINE_TESTS = {"test_thinking_compat.py"}

# 用例里写死的端口（做并行分组用）。**宽度是判据**：只认 `PORT =` 会漏掉
# `PORT_SELF` / `PORT_FAKE` / `API_PORT` / `MCP_PORT` —— 实测
# test_outline_branches_api_http.py 用 `PORT_SELF=8941`，漏了它就会与另一个
# 占 8941 的用例并发双绑。判据锁在 tests/unit/test_runner_parallel.py。
_PORT_RE = re.compile(r"(?:^|[^A-Za-z0-9_])(?P<name>[A-Za-z_]*port[A-Za-z_]*)\s*=\s*(\d{4,5})"
                      r"|127\.0\.0\.1:(\d{4,5})", re.IGNORECASE)
# 59999 = 用例刻意选的"必然无人监听"端口，不算占用
_IGNORED_PORTS = {"59999"}


def ports_used_by(path: Path) -> set:
    """用例源码里出现的固定端口（字符串形式，便于分组与报错）。"""
    try:
        txt = path.read_text(encoding="utf-8", errors="ignore")
    except Exception:                                    # noqa: BLE001
        return set()
    got = set()
    for m in _PORT_RE.finditer(txt):
        num = m.group(2) or m.group(3)
        if num and num not in _IGNORED_PORTS:
            got.add(num)
    return got


def group_tests_by_port(test_files) -> list:
    """把用例分组成“组内必须串行、组间可以并发”的批次。

    规则（每一条都有实测代价，见 run_tests 的 docstring）：
    1. 无端口的用例各自一组（否则并行度退化）；
    2. **端口有交集就同组**（不是"签名相同"才算）——`{8941}` 与 `{8941,8942}`
       签名不同却抢同一端口，按签名分组会让它们并发双绑；
    3. 用并查集取端口连通分量。

    返回 list[list[Path]]，顺序稳定（便于结果与串行一致）。
    """
    key_of = {}
    for tf in test_files:
        ps = ports_used_by(tf)
        key_of[tf] = tuple(sorted(ps)) if ps else ("__solo__", tf.name)

    parent = {k: k for k in set(key_of.values())}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    owner = {}
    for k in parent:
        if k[0] == "__solo__":
            continue
        for p in k:
            owner.setdefault(p, []).append(k)
    for _p, keys in owner.items():
        for other in keys[1:]:
            ra, rb = find(keys[0]), find(other)
            if ra != rb:
                parent[rb] = ra

    buckets = {}
    order = []
    for tf in test_files:
        root = find(key_of[tf])
        if root not in buckets:
            buckets[root] = []
            order.append(root)
        buckets[root].append(tf)
    return [buckets[r] for r in order]


def run_tests(root: Path, pattern: str = "test_*.py", verbose: bool = False,
              jobs: int = 0) -> dict:
    """统一测试运行器：发现并运行 tests/ 下所有自定义测试脚本。

    本项目测试是自定义运行器（main() + PASS/FAIL 计数），不是 pytest。
    返回 {"total": N, "passed": N, "failed": N, "errors": [...]}。

    ## 并行（2026-11-28，实测 5.1x）
    全量串行实测 399 秒，其中 322 次解释器启动只占 26 秒（6.5%）—— 时间是
    均匀摊在用例里的**真活**，靠"少跑"省不掉。但本机 20 核，用例本身互不相干，
    可以真并发。实测（34 个起服务的用例，串行 79.9 秒 → 并行 15.7 秒）。
    ⚠️ **不能无脑并发**：用例里写死了固定端口（8917–8963 共 38 处），
    同端口的两个文件并发会**双绑/健康检查打到别人的实例** → 假红。
    实测无脑 12 线程把 test_factory_api_http / test_prompt_factory_http /
    test_review_structure_api_http 三个打红（它们共用 8947/8941）。
    所以按**端口连通分量**分组（见 group_tests_by_port）：同组内串行、组间并发。
    端口从源码扫，扫不出来的一律各自成组（保守：宁可慢，不许假红）。
    """
    import subprocess

    tests_dir = root / "tests"
    if not tests_dir.is_dir():
        # 2026-11-28：安装态（工作区）里 tests/ 不随包分发。原来这里返回
        # total=0/failed=0，`nfctl test` 于是退 0 —— **"一个用例都没跑"被报成"全部通过"**，
        # 安装包验收看到的就是这个绿。改成 not_run 标记，渲染层与退出码都按"未执行"处理。
        return {"total": 0, "passed": 0, "failed": 0, "not_run": True,
                "errors": ["tests/ 目录不存在（安装态不随包分发）—— 本项未执行，不代表通过"]}

    # 收集所有 test_*.py 文件（排除 e2e/ —— 那些需要 Playwright + 特殊环境）
    test_files = sorted(tests_dir.glob(f"unit/{pattern}")) + sorted(tests_dir.glob(f"http/{pattern}"))
    if not test_files:
        return {"total": 0, "passed": 0, "failed": 0, "not_run": True,
                "errors": ["未找到匹配的测试文件（%s）—— 本项未执行，不代表通过" % pattern]}

    python_exe = root / ".venv" / "Scripts" / "python.exe"
    if not python_exe.exists():
        python_exe = Path(sys.executable)  # 回退到当前解释器

    results = {"total": 0, "passed": 0, "failed": 0, "errors": [], "details": []}

    # 子进程输出必须按 UTF-8 读，并强制子进程按 UTF-8 写（2026-10-03）。
    #
    # 原先这两处都没写：`text=True` 走本地编码（本机 cp936），而 40+ 个测试脚本
    # 开头就把自己的 stdout 换成 UTF-8（项目惯例）→ 父进程按 cp936 解 UTF-8 字节，
    # **解码异常发生在读取线程里**：communicate() 返回 stdout=None，
    # 紧接着 `proc.stdout.splitlines()` 抛 AttributeError，被下面 except 记成
    # “错误: 'NoneType' object has no attribute 'splitlines'”。
    # 后果不是崩溃，而是**结果不可信**：那几个用例的通过/失败根本没读到，
    # 报告里只剩一句看不懂的 NoneType（实测 7 个用例命中，一度被当成"7 个测试挂了"）。
    # 修法用项目既有惯例：给子进程 PYTHONIOENCODING=utf-8 + 父进程按 utf-8 解码
    # （errors="replace" 兜底：日志宁可显示成 ?，也不许再变成 None）。
    child_env = dict(os.environ)
    child_env["PYTHONIOENCODING"] = "utf-8"
    # 许可协议总闸（2026-11-18）：测试跑在临时根上，那些根当然没签过字。
    # 官方运行器统一注入测试豁免（判据见 utils/license.py 的 ENV_BYPASS）——
    # 出声放在这里（不放在 license.py 里：那行字会落进被快照的日志文件，
    # 把“盘点前后工作区逐字节不变”那条判据打红，红得还看不出原因）。
    # 反证在 tests/unit/test_license_gate.py：它显式清掉本变量验真拦。
    child_env["NF_LICENSE_ACK"] = "1"
    print("  [i] 测试豁免：NF_LICENSE_ACK=1（许可协议总闸在测试中放行；"
          "真拦判据见 test_license_gate.py）")
    # NF_ROOT 毒化防护（2026-10-07 实测）：用户级 NF_ROOT 会被 nf_api 当作
    # `--root` 的默认值（nf_api.py:2624），测试起的临时根服务器就全被钉回
    # 真实仓库 —— 临时配置的 vault/agent_mode 不生效、models/switch 把真
    # config/system.yaml 整份 safe_dump（注释全丢）、夹具断言对着空仓库全红。
    # 测试子进程一律不继承该变量（要指根的用例自己传 --root）。
    child_env.pop("NF_ROOT", None)

    # 临时根收口（2026-11-23 实测）：测试是各自 `tempfile.mkdtemp()` 建根，
    # **69 个文件从不清理**。一天跑十几次全量，本机 Temp 里堆到 **46,188 个** nf_* 目录、
    # 8.6 GB；随后 e2e 报 `net::ERR_NO_BUFFER_SPACE`（Windows 句柄/缓冲区耗尽），
    # 被当成"界面坏了"排查了两轮 —— 实际是**测试把机器跑坏了**。
    #
    # 修法选在根上，而不是逐个补 try/finally：
    #   给子进程一个本轮的 TMPDIR，跑完整棵删掉。Python 的 tempfile.mkdtemp 尊重
    #   TMPDIR/TEMP/TMP，所以 69 个文件一行都不用改，将来新写的测试也自动受益。
    # 为什么不用 addCleanup 那类逐文件修：面广、易漏、且改测试代码会动到它们自己的判据。
    _session_tmp = Path(tempfile.mkdtemp(prefix="nf_testrun_"))
    child_env["TMPDIR"] = str(_session_tmp)
    child_env["TEMP"] = str(_session_tmp)
    child_env["TMP"] = str(_session_tmp)

    # ---- 端口分组（并行的前提；实现唯一一份在 group_tests_by_port）----
    # groups 是 list[list[Path]]：每个内层列表内部必须串行，列表之间可以并发。
    groups = group_tests_by_port(test_files)

    def _run_one(tf: Path) -> dict:
        """跑一个用例，返回结果分片（线程内安全：只读 child_env，不碰 results）。"""
        rel = tf.relative_to(root)
        cmd = [str(python_exe), str(tf)]
        if tf.name in FORCE_OFFLINE_TESTS:
            cmd.append("--offline")            # 强制离线：绝不真实调 LLM
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=child_env,
                timeout=1200,
                cwd=str(root),
            )
            out = proc.stdout or ""            # 不再假定它一定不是 None
            # 自定义运行器：exit 0 = 全 PASS，非 0 = 有 FAIL
            passed = proc.returncode == 0
            # 退出码不可靠的测试：解析 stdout 的失败标记兜底
            if passed and tf.name in NO_EXITCODE_TESTS:
                fail_markers = [l for l in out.splitlines()
                                if l.strip().startswith("失败项") and "失败项: " in l
                                and l.split("失败项: ", 1)[1].strip()]
                passed = not fail_markers
            if passed:
                frag = {"ok": 1, "fail": 0, "errors": []}
                if verbose:
                    frag["detail"] = {"file": str(rel), "status": "PASS",
                                      "output": out[-500:]}
                return frag
            # 提取 FAIL 行
            fail_lines = [l for l in out.splitlines() if "FAIL" in l or "ERROR" in l]
            return {"ok": 0, "fail": 1, "errors": [{
                "file": str(rel),
                "exit_code": proc.returncode,
                "failures": fail_lines[:10],
                # 没有 FAIL 行 = 多半是**崩溃**（异常在第一个断言之前）。
                # 此前只存 failures，于是 CI 上只剩一个文件名，谁也不知道为什么红
                # （2026-11-16 实测：本地 286/286，CI 上两个文件"失败"且零线索）。
                "stdout_tail": out[-1600:],
                "stderr": proc.stderr[-600:] if proc.stderr else "",
            }]}
        except subprocess.TimeoutExpired:
            return {"ok": 0, "fail": 1,
                    "errors": [{"file": str(rel), "error": "超时（1200s）"}]}
        except Exception as e:                            # noqa: BLE001
            return {"ok": 0, "fail": 1,
                    "errors": [{"file": str(rel), "error": str(e)}]}

    def _run_group(files) -> list:
        return [_run_one(tf) for tf in files]

    # jobs：0 = 自动（CPU 数，上限 12 —— 再多只是抢 IO，实测 12 与 8 同档）
    if jobs <= 0:
        jobs = min(12, (os.cpu_count() or 4))
    jobs = max(1, min(jobs, len(groups)))

    # 组间并发、组内串行。--jobs 1 时退回完全串行（等价旧行为，用于排查）。
    if jobs == 1 or len(groups) == 1:
        frags = []
        for batch in groups:
            frags.extend(_run_group(batch))
    else:
        from concurrent.futures import ThreadPoolExecutor
        frags = []
        with ThreadPoolExecutor(max_workers=jobs) as ex:
            # map 保序：结果与串行顺序一致，失败清单读起来更稳
            for chunk in ex.map(_run_group, groups):
                frags.extend(chunk)

    # 汇总（唯一写 results 的地方，不在线程里）
    for frag in frags:
        results["total"] += 1
        results["passed"] += frag["ok"]
        results["failed"] += frag["fail"]
        results["errors"].extend(frag["errors"])
        if frag.get("detail"):
            results["details"].append(frag["detail"])
    results["parallel_jobs"] = jobs
    results["port_groups"] = sum(1 for batch in groups if len(batch) > 1)

    # 收摊：删掉本轮所有临时根（连同子进程在里面建的一切）。
    # 删不掉不算失败（文件可能被还没退干净的句柄占着）—— 但要把数量打出来，
    # 免得"清理没生效"又变成静默的假绿。
    try:
        shutil.rmtree(_session_tmp, ignore_errors=True)
    except Exception:                                   # noqa: BLE001
        pass

    return results


def render_test_results(d: dict) -> str:
    lines = ["统一测试运行器", ""]
    if d.get("not_run"):
        lines.append("  未执行（不是一个用例都没失败，是根本没跑）")
    lines.append("  总计: %d  通过: %d  失败: %d" % (d["total"], d["passed"], d["failed"]))
    if d.get("parallel_jobs"):
        lines.append("  并行度: %d 个 worker（同端口的用例自动串行，共 %d 个端口组）"
                     % (d["parallel_jobs"], d.get("port_groups", 0)))
    if d["errors"]:
        lines.append("")
        lines.append("失败详情:")
        for err in d["errors"]:
            # 2026-11-23 修：这里的元素**不一定是 dict**。超时/异常两条分支里
            # 确实写的是 {"file":…,"error":…}，但 `--pattern` 之类的窄跑路径会把
            # 普通字符串塞进来（实测 `nfctl test --pattern test_dry` 直接
            # AttributeError: 'str' object has no attribute 'get' —— 命令本身崩了，
            # 于是"跑某个用例"这件事完全不可用，报错还指向渲染器而不是被测对象）。
            if not isinstance(err, dict):
                lines.append("  — %s" % err)
                continue
            lines.append("  — %s" % err.get("file", "?"))
            if "error" in err:
                lines.append("    错误: %s" % err["error"])
            if "failures" in err:
                for f in err["failures"][:5]:
                    lines.append("    %s" % f)
            # 崩溃（没有 FAIL 行）时，退出码 + 输出尾部才是唯一线索
            if not err.get("failures") and "error" not in err:
                lines.append("    退出码: %s（没有 FAIL 行 → 多半是崩溃）"
                             % err.get("exit_code"))
                tail = (err.get("stdout_tail") or "").strip()
                if tail:
                    lines.append("    输出尾部：")
                    for ln in tail.splitlines()[-10:]:
                        lines.append("      " + ln)
                se = (err.get("stderr") or "").strip()
                if se:
                    lines.append("    stderr：")
                    for ln in se.splitlines()[-8:]:
                        lines.append("      " + ln)
    if d["failed"] == 0 and d["total"] > 0:
        lines.append("")
        lines.append("→ 全部通过。")
    return "\n".join(lines)


# ---------------------------------------------------------------- main
# ---------------------------------------------------------------------------
# release-check：把“发版前必跑”的那串检查变成一条命令
#
# 为什么需要：这些检查此前散在 CHANGELOG / AGENTS / 验收报告里，全靠人记着跑 ——
# 而 e2e 视觉验收已经因此**长期潜伏红色**（2026-09-29 才发现它本机 0 通过）。
# “写在文档里的纪律”等于没有纪律，写成一条命令才算数。
# ---------------------------------------------------------------------------

E2E_SUITES = ("ux", "metrics", "discuss-ui", "discuss-api")
# payload 里“用户可见入口”清单：任一与工作区不一致 → 包是旧的（改了代码没重打包）。
# ⚠️ 清单要覆盖**改了就影响产物**的链路，不只是最外层几个入口 —— 2026-10-03 复核发现
# 原清单只有 6 个文件，而当天改动的 llm_client / material_state / stage1 / stage4 /
# orchestrator / 新增域模块全不在内，等于“改了半个产品、核验照样绿”。
PAYLOAD_MUST_MATCH = [
    "scripts/nf_api.py", "scripts/nf_mcp.py",
    "scripts/nf_mcp_stdio_bridge.py", "scripts/nf_mcp_handshake_check.py",
    "scripts/nfctl.py", "scripts/utils/cost_tracker.py",
    # 归并 / 写作 / 编排主链路 + 状态机与审批策略（B1-B4）
    "scripts/utils/llm_client.py", "scripts/utils/material_state.py",
    "scripts/utils/approval_policy.py", "scripts/stage1_consolidate.py",
    "scripts/stage4_writing.py", "scripts/orchestrator.py",
    "scripts/nf_api_domains/setting_state.py",
    # 2026-12-03：讨论读写与许可闸也进“打出来的包必须与工作区一致”清单 ——
    # 这两处改坏/忘重打包，界面会显示旧行为，而 release-check 原本只看主链路。
    "scripts/nf_api_domains/discuss_thread.py", "scripts/utils/discussion.py",
    "scripts/utils/license.py",
    "prompts/stage1_materials.md", "config/system.yaml",
    "config/project.yaml.example",
]


def _port_busy(port):
    import socket
    s = socket.socket()
    s.settimeout(0.6)
    try:
        s.connect(("127.0.0.1", port))
        return True
    except OSError:
        return False
    finally:
        try:
            s.close()
        except OSError:
            pass


def _run_step(name, cmd, root, timeout=1800):
    """跑一个子步骤。文件不存在 → SKIP（未执行 ≠ 失败）。"""
    import subprocess
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, cwd=str(root),
                           timeout=timeout, encoding="utf-8", errors="replace")
    except subprocess.TimeoutExpired:
        return {"name": name, "status": "FAIL", "tail": "超时（%ds）" % timeout}
    except FileNotFoundError as e:
        return {"name": name, "status": "SKIP", "tail": "缺可执行文件: %s" % e}
    tail = (p.stdout or "")[-600:].strip()
    return {"name": name, "status": "PASS" if p.returncode == 0 else "FAIL",
            "exit": p.returncode, "tail": tail}


def _e2e_reason(root):
    """视觉验收起不来的**前置**原因（返回空串=可跑）。

    起服务本身不在这里了 —— 见 `_e2e_step` 的说明。
    """
    if not (root / "console" / "renderer" / "dist").is_dir():
        return "console/renderer/dist 不存在（先 npm run build）"
    try:
        import importlib.util
        if importlib.util.find_spec("playwright") is None:
            return ("未装 playwright（pip install -r requirements-dev.txt，"
                    "再 playwright install chromium）")
    except Exception:                                       # noqa: BLE001
        pass
    return ""


def _e2e_step(root, python_exe, only="ux"):
    """视觉验收（唯一实现：tests/e2e/run_all.py）。

    2026-11-17 收口：此前这里自己 spawn 四个固定端口服务，而 run_all 是另一份实现 ——
    “端口被占就 SKIP”的老毛病也在这儿（本机 8091 常被占，于是这条闸门长期形同虚设）。
    现在端口挑选 / 起停 / 状态残留 / 只杀自己起的 PID 全归 run_all，
    这里只做 release-check 需要的 SKIP 语义转换。
    """
    reason = _e2e_reason(root)
    if reason:
        return {"name": "e2e 视觉验收", "status": "SKIP", "tail": reason}
    r = _run_step("e2e 视觉验收",
                  [str(python_exe), str(root / "tests" / "e2e" / "run_all.py"),
                   "--only", only], root, timeout=1800)
    # run_all 对“缺依赖/缺服务”以 0 退出并在汇总里写“未执行 N” —— 那不是 PASS。
    # 直接把未执行当 PASS 会让 release-check 谎报全绿（比没闸门更糟）。
    tail = r.get("tail") or ""
    if r["status"] == "PASS" and "未执行 %d" % len(only.split(",")) in tail:
        r["status"] = "SKIP"
    return r


def _check_prompt_factory(root, python_exe):
    """出厂提示词副本完整性（`prompts/factory/`）。

    判据分层，别把两件事混成一个红灯：
    - **缺副本**（某模板有、factory 里没有）→ FAIL：用户改坏后真的没得还原；
    - **内容不一致** → WARN 语义的 PASS：本地改过模板时这是正常的，
      发版前跑 `python scripts/prompt_factory.py --sync --yes` 更新即可。
    """
    script = root / "scripts" / "prompt_factory.py"
    if not script.exists():
        return {"name": "出厂提示词副本", "status": "SKIP",
                "tail": "scripts/prompt_factory.py 不存在"}
    import subprocess
    try:
        p = subprocess.run([str(python_exe), str(script), "--check"],
                           cwd=str(root), capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=120)
        out = (p.stdout or "").strip().splitlines()
        tail = out[-1] if out else "(无输出)"
    except Exception as e:                                  # noqa: BLE001
        return {"name": "出厂提示词副本", "status": "SKIP",
                "tail": "执行失败: " + type(e).__name__}
    missing = "没有出厂副本" in "\n".join(out)
    return {"name": "出厂提示词副本", "status": "FAIL" if missing else "PASS",
            "tail": tail}


def _packaged_version(dist):
    """打包产物里**真正的**版本号（2026-12-03 修）。

    原来只读 `dist/latest.yml`。但 `npm run pack`（--dir 冒烟打包）不会重写它，
    于是打了 0.9.17 之后 release-check 仍报 `version=0.9.16` —— 看起来像"包没打上"。
    现在优先读 `win-unpacked/resources/app.asar` 的 package.json（和 dsh_diag 同一份
    解析），读不到才退回 latest.yml。
    """
    asar = dist / "win-unpacked" / "resources" / "app.asar"
    try:
        from nf_api_domains.dsh_diag import _read_asar_package
        pkg = _read_asar_package(asar) or {}
        v = str(pkg.get("version") or "")
        if v:
            return v
    except Exception:                                        # noqa: BLE001
        pass
    return _latest_yml_version(dist)


def _latest_yml_version(dist):
    try:
        for line in (dist / "latest.yml").read_text(
                encoding="utf-8", errors="replace").splitlines():
            if line.startswith("version:"):
                return line.split(":", 1)[1].strip()
    except Exception:                                        # noqa: BLE001
        pass
    return ""


def payload_config_leaks(payload_root):
    """返回 payload/config 下不应随安装包发布的本地/私密配置文件。

    2026-12-30（用户要求发布前清掉本机目录设置）：`config/` 里混着
    gitignored 的本机文件（*.local.yaml / project.yaml / license_ack.json / history/），
    它们只能存在作者工作区，不能给用户装机。打包与播种两侧都已排除，这里在发版前
    再对**真正解包后的 payload**查一遍，避免"只改了源码、旧包还在"假绿。
    """
    cfg = Path(payload_root) / "config"
    leaks = []
    if not cfg.is_dir():
        return leaks
    for p in cfg.rglob("*"):
        if not p.is_file():
            continue
        rel = p.relative_to(cfg).as_posix()
        low = rel.lower()
        name = p.name.lower()
        if (low == "project.yaml"
                or name.endswith((".local.yaml", ".local.yml"))
                or name == "license_ack.json"
                or low.startswith("history/")
                or ".bak" in name):
            leaks.append("config/" + rel)
    return sorted(set(leaks))


def _dist_step(root):
    """核对“装出来的包”是否仍与工作区一致 —— 抓“改了代码但没重打包”。"""
    import hashlib

    dist = root / "console" / "dist"
    latest = dist / "latest.yml"
    payload_root = dist / "win-unpacked" / "resources" / "payload"
    if not latest.exists() or not payload_root.is_dir():
        return {"name": "打包产物核验", "status": "SKIP", "tail": "console/dist 下无产物（尚未打包）"}

    ver = _packaged_version(dist)
    yml_ver = _latest_yml_version(dist)
    stale_note = ("" if (not yml_ver or yml_ver == ver)
                  else "（latest.yml 仍是 %s：这次只跑了 --dir 冒烟打包）" % yml_ver)

    stale = []
    for rel in PAYLOAD_MUST_MATCH:
        src = root / rel
        dst = payload_root / rel
        if not src.exists():
            continue
        if not dst.exists():
            stale.append(rel + "（payload 内缺失）")
            continue
        h = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()      # noqa: E731
        if h(src) != h(dst):
            stale.append(rel)
    leaks = payload_config_leaks(payload_root)
    if leaks:
        return {"name": "打包产物核验", "status": "FAIL",
                "tail": "payload/config 混入本机/私密配置（发布前必须重打包）: %s"
                        % "、".join(leaks[:8])}
    if stale:
        return {"name": "打包产物核验", "status": "FAIL",
                "tail": "payload 落后于工作区: %s —— 需 bump SEED_VERSION 后重打包（先 bump 再 dist）"
                        % "、".join(stale)}
    return {"name": "打包产物核验", "status": "PASS",
            "tail": "version=%s%s，payload 与工作区一致（%d 个关键文件已比对）"
                    % (ver, stale_note, len(PAYLOAD_MUST_MATCH))}


def release_check(root: Path, skip_e2e: bool = False) -> dict:
    """发版前必跑清单，一条命令跑完。返回 {"ok": bool, "steps": [...]}。

    判据：任一 FAIL → ok=False（exit 1）；SKIP **不算失败**（缺依赖/缺外部服务 = 未执行）。
    """
    python_exe = root / ".venv" / "Scripts" / "python.exe"
    if not python_exe.exists():
        python_exe = Path(sys.executable)

    steps = [_run_step("质量门（pyflakes BLOCK 必须 0）",
                       [str(python_exe), str(root / "scripts" / "quality_gate.py")], root, 300)]

    # 泄露扫描（2026-12-06 补）：这条原来**不在发版闸里** —— 于是 0.10.0 带着
    # 作者真名 / 本机真实库路径发了出去（CI 天天红的就是它，但本地发版不看它）。
    # 词表是本地文件（不进 Git）；没有词表就记 SKIP 并写明原因，不假装通过。
    leak_list = root / "ci" / "blacklist.txt"
    if leak_list.is_file():
        steps.append(_run_step("泄露扫描（真名 / 本机路径必须零命中）",
                               [str(python_exe), str(root / "scripts" / "leak_scan.py"),
                                "--list", str(leak_list)], root, 300))
    else:
        steps.append({"name": "泄露扫描（真名 / 本机路径必须零命中）",
                      "status": "SKIP",
                      "tail": "没有 ci/blacklist.txt（本机词表不进 Git）；"
                              "CI 侧用 LEAK_BLACKLIST 注入 —— 本地这次没体检"})

    t = run_tests(root)
    steps.append({
        "name": "全量测试（tests/unit + tests/http）",
        # 2026-11-28：not_run（安装态无 tests/）必须记 SKIP，不能记 PASS ——
        # `t["total"]` 为 0 时旧判据已经会 FAIL，但"未执行"与"跑了且挂了"
        # 是两件事，报成 FAIL 会让人去查不存在的失败用例。
        "status": "SKIP" if t.get("not_run") else
                  ("PASS" if (t["total"] and t["failed"] == 0) else "FAIL"),
        "tail": ("未执行：tests/ 不在本工作区（安装态不随包分发）" if t.get("not_run")
                 else "总计 %d · 通过 %d · 失败 %d" % (t["total"], t["passed"], t["failed"])),
    })

    steps.append(_run_step("MCP 真机握手（官方 SDK → 垫片 → 8766 → 8765）",
                           [str(python_exe), str(root / "scripts" / "nf_mcp_handshake_check.py")],
                           root, 300))

    # 出厂提示词副本（2026-10-31）：缺了就是“用户改坏后没保底”。判据只报不拦
    # —— 本地改过模板时差异是正常的，真正的失败是**缺副本**（那才无法还原）。
    steps.append(_check_prompt_factory(root, python_exe))

    if skip_e2e:
        steps.append({"name": "e2e 视觉验收", "status": "SKIP", "tail": "--skip-e2e 指定跳过"})
    else:
        steps.append(_e2e_step(root, python_exe))

    steps.append(_dist_step(root))
    return {"ok": all(s["status"] != "FAIL" for s in steps), "steps": steps}


def render_release_check(data) -> str:
    lines = ["绒花墨坊 · 发版前检查", "=" * 62]
    for s in data["steps"]:
        mark = {"PASS": "✅", "FAIL": "❌", "SKIP": "⏭️"}.get(s["status"], "?")
        lines.append("%s %-42s %s" % (mark, s["name"], s["tail"] or ""))
    lines.append("=" * 62)
    bad = [s["name"] for s in data["steps"] if s["status"] == "FAIL"]
    skipped = [s["name"] for s in data["steps"] if s["status"] == "SKIP"]
    if bad:
        lines.append("❌ 未通过：%s" % "、".join(bad))
    else:
        lines.append("✅ 通过" + ("（跳过 %s —— 未执行 ≠ 失败，但发版前请确认这是有意的）"
                                % "、".join(skipped) if skipped else ""))
    return "\n".join(lines)


# ---------------------------------------------------------------- 模型/供应商切换通道自检
def _load_env_light(root: Path) -> None:
    """把项目 `.env` 读进 os.environ（**不覆盖**已存在的同名变量）。

    只读、无副作用。刻意不 import llm_client（那会拉进 validator 等一整条链）。
    """
    p = root / ".env"
    if not p.exists():
        return
    try:
        raw = p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return
    for line in raw.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k, v = k.strip(), v.strip().strip('"').strip("'")
        if k and k not in os.environ:
            os.environ[k] = v


def _mask_key(value: str) -> str:
    """脱敏：前 3 后 4。长度不足 8 一律不显示（防“前后拼出全串”）。"""
    return (value[:3] + "..." + value[-4:]) if len(value) >= 8 else ("(已设置)" if value else "")


def _live_probe(base_url: str, key: str, model: str) -> tuple:
    """发一次最小 chat 请求验证端点。返回 (ok, detail)。"""
    payload = {"model": model,
               "messages": [{"role": "user", "content": "ping"}],
               "max_tokens": 8}
    req = urllib.request.Request(
        base_url.rstrip("/") + "/chat/completions",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json",
                 "Authorization": "Bearer " + key},
        method="POST")
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return True, "HTTP 200（回显 model=" + str(data.get("model", "?")) + "）"
    except urllib.error.HTTPError as e:
        return False, "HTTP %s: %s" % (e.code, e.read().decode("utf-8", "replace")[:200])
    except Exception as e:                                    # noqa: BLE001
        return False, repr(e)


def collect_model_check(root: Path, provider: str = None, live: bool = False) -> dict:
    """检查“换模型 / 换供应商”这条通道是否真的通（离线；`--live` 才发请求）。

    ## 为什么值得单独做一条命令

    换模型失败的代价不是"报个错"，而是**该角色静默哑火**：模型名跨供应商不通用，
    而本项目对 400/404 是 `raise`、**不走 fallback**（见 `llm_client._post_chat`），
    于是"切了 provider 却留着旧模型名"会让这个角色彻底不出活。

    本命令把这条链上所有会挡人的点一次列清：
      ① 配置完整性（base_url / api_key_env）
      ② Key 是否就位（**只输出脱敏值**，前 3 后 4）
      ③ 各角色的 provider/id 与 `available_models` 是否自洽
      ④ fallback 链是否**跨供应商**（本项目 fallback 复用当前 provider 的端点与 Key，跨了必 404）
      ⑤ 模型白名单是否覆盖各角色当前模型（GUI `/models/switch` 默认 strict 校验）
      ⑥ `--live`：实测一次最小请求（默认**不发**，保持零 token）
    """
    _load_env_light(root)
    cfg = _read_yaml(root / "config" / "system.yaml", {}) or {}
    providers = cfg.get("providers") or {}
    models_cfg = cfg.get("model") or {}

    issues, warnings, entries = [], [], []
    targets = [provider] if provider else list(providers)
    if provider and provider not in providers:
        return {"ok": False, "providers": [],
                "issues": ["provider“%s”不存在（config/system.yaml 里只有：%s）"
                           % (provider, "、".join(providers) or "无")],
                "warnings": []}

    for pid in targets:
        prov = providers.get(pid)
        if not isinstance(prov, dict):
            issues.append("provider“%s”配置不是字典，已跳过" % pid)
            continue
        base_url = str(prov.get("base_url") or "")
        key_env = str(prov.get("api_key_env") or "")
        key_val = os.environ.get(key_env, "") if key_env else ""
        avail = [str(x) for x in (prov.get("available_models") or [])]
        fb = [str(x) for x in (prov.get("fallback") or [])]

        entry = {"provider": pid, "base_url": base_url, "api_key_env": key_env,
                 "key_present": bool(key_val), "key_mask": _mask_key(key_val),
                 "available_models": avail, "fallback": fb, "roles": [], "live": []}

        if not base_url:
            issues.append("%s：缺 base_url（客户端无法构造请求）" % pid)
        if not key_env:
            issues.append("%s：缺 api_key_env（不知道该读哪个环境变量）" % pid)
        elif not key_val:
            issues.append("%s：`%s` 未配置 —— 在项目 .env 里补上（.env 不进 git）" % (pid, key_env))
        if not avail:
            warnings.append("%s：available_models 为空 → 该 provider 的模型下拉会是空的，"
                            "且所有模型名都过不了白名单校验" % pid)

        # ③ 角色 ↔ 供应商自洽
        for role, spec in models_cfg.items():
            if not isinstance(spec, dict) or str(spec.get("provider") or "") != pid:
                continue
            mid = str(spec.get("id") or "")
            ok = (mid in avail) if avail else None
            entry["roles"].append({"role": role, "model": mid, "in_available": ok})
            if ok is False:
                issues.append("%s/%s：模型“%s”不在 available_models 内 → 调用时会 404"
                              "（本项目 404 是 raise，不走 fallback）" % (pid, role, mid))

        # ④ fallback 跨供应商
        for fm in fb:
            if avail and fm not in avail:
                issues.append("%s：fallback 里的“%s”不在本 provider 的 available_models 内。"
                              "fallback 复用**当前 provider** 的端点与 Key，"
                              "放别家模型名 = 一跳就 404 并吃掉整条链" % (pid, fm))

        # ⑥ 实测
        if live and base_url and key_val:
            seen = set()
            for r in entry["roles"]:
                mid = r["model"]
                if not mid or mid in seen:
                    continue
                seen.add(mid)
                ok, detail = _live_probe(base_url, key_val, mid)
                entry["live"].append({"model": mid, "ok": ok, "detail": detail})
                if not ok:
                    issues.append("%s/%s：实测失败 —— %s%s" % (
                        pid, mid, detail,
                        "（若为 404，试把 base_url 结尾的 /v1 去掉或加上）" if "404" in detail else ""))

        entries.append(entry)

    # ⑤ 白名单覆盖面
    try:
        from utils import model_registry
        allowed, _src = model_registry.load_registered_models(cfg, root)
        missing = []
        for role, spec in models_cfg.items():
            if not isinstance(spec, dict):
                continue
            mid = str(spec.get("id") or "")
            if mid and mid not in allowed:
                missing.append("%s→%s" % (role, mid))
        if missing:
            issues.append("模型白名单未覆盖：" + "、".join(missing) +
                          "（GUI 切换默认 strict 校验会 400；请在“模型”页手动添加，"
                          "或写进该 provider 的 available_models）")
        whitelist = {"size": len(allowed), "missing": missing}
    except Exception as e:                                    # noqa: BLE001
        whitelist = {"size": 0, "missing": []}
        warnings.append("白名单校验跳过：" + str(e)[:120])

    return {"ok": not issues, "providers": entries, "issues": issues,
            "warnings": warnings, "whitelist": whitelist, "live": bool(live)}


def render_model_check(data: dict) -> str:
    lines = ["===== 模型 / 供应商切换通道自检 ====="]
    for e in data.get("providers", []):
        lines.append("")
        lines.append("[%s]" % e["provider"])
        lines.append("  base_url     : %s" % (e["base_url"] or "(缺失)"))
        lines.append("  api_key_env  : %s" % (e["api_key_env"] or "(缺失)"))
        lines.append("  key          : %s" % (e["key_mask"] or "未配置"))
        lines.append("  可用模型(%d)  : %s" % (len(e["available_models"]),
                                            "、".join(e["available_models"]) or "（空）"))
        if e["fallback"]:
            lines.append("  fallback     : %s" % "、".join(e["fallback"]))
        for r in e["roles"]:
            mark = {True: "✓", False: "✗ 不在清单内", None: "? 清单为空"}[r["in_available"]]
            lines.append("    %-10s → %-22s %s" % (r["role"], r["model"], mark))
        for lv in e.get("live", []):
            lines.append("    live %-20s %s" % (lv["model"], lv["detail"]))
    if data.get("whitelist"):
        wl = data["whitelist"]
        lines.append("")
        lines.append("白名单登记模型数：%d" % wl.get("size", 0))
    lines.append("")
    if data.get("issues"):
        lines.append("发现问题（%d）：" % len(data["issues"]))
        for i in data["issues"]:
            lines.append("  ✗ " + i)
    else:
        lines.append("没有发现问题。")
    for w in data.get("warnings", []):
        lines.append("  ⚠ " + w)
    if not data.get("live"):
        lines.append("")
        lines.append("（未实测网络请求 —— 加 --live 会对每个在用模型发一次最小调用，"
                     "默认保持零 token）")
    return "\n".join(lines)


def main(argv=None):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    # --json / --root 在子命令**前或后**都要能用。
    # argparse 默认只认前置（`nfctl.py --json status`），但最自然的写法是
    # `nfctl.py status --json` —— 后者不认就等于给 Agent 埋了个坑。
    # 两处都挂，且都用 SUPPRESS：加上不设默认值，避免子解析器把前置写法
    # 已经设好的 True 覆盖回 False（argparse 的经典坑）。
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--root", default=argparse.SUPPRESS,
                        help="项目根（默认取本脚本所在项目；用于对其它书档做只读检查）")
    common.add_argument("--json", action="store_true", default=argparse.SUPPRESS,
                        help="输出机器可读 JSON")

    ap = argparse.ArgumentParser(description="绒花墨坊 Agent 只读控制台", parents=[common])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status", parents=[common], help="一屏全景（离线，不需要 nf_api）")
    p_beat = sub.add_parser("beat", parents=[common],
                            help="报一步进度（执行方用：界面上看得见“现在在做什么、停了多久”）")
    p_beat.add_argument("kind", nargs="?", default="run",
                        help="动作类型：read / write / check / run / review / wait / done")
    p_beat.add_argument("target", nargs="?", default="", help="在做哪一件（如：第 3 章）")
    p_beat.add_argument("--note", default="", help="补充一句（如：写 data/chapters/raw/03.md）")
    sub.add_parser("beat-status", parents=[common], help="读当前进度（不启动服务）")
    p_prod = sub.add_parser("products", parents=[common],
                            help="产物闸：看等批的版本 / 把现有产物搬进候选区（搬完仍需界面批准）")
    p_prod.add_argument("action", nargs="?", default="list", choices=["list", "adopt"],
                        help="list=列等批的版本；adopt=把正式路径上现有的产物搬进候选区（不自动批准）")
    p_prod.add_argument("--stage", type=int, default=None,
                        help="只处理某个阶段（1~6；不填=全部）")
    p_q = sub.add_parser("questions", parents=[common],
                         help="要你定的事：列清单 / 从结构指标生成（**作答只归界面**）")
    p_q.add_argument("action", nargs="?", default="list", choices=["list", "refresh"],
                     help="list=看等作者定的清单；refresh=按 data/review/structure.json 生成")
    sub.add_parser("check", parents=[common], help="环境自检（含 YAML 重复键）")
    sub.add_parser("doctor", parents=[common], help="数据一致性自检（产物完整性/孤儿文件/数据库）")
    sub.add_parser("homo", parents=[common],
                   help="同质化/退化报告（stage4 落盘后自动生成；零 token 只读）")
    p_cl = sub.add_parser("cliche", parents=[common],
                          help="病灶词扫描（零 token 只读；默认全书逐章）")
    p_cl.add_argument("--chapter", type=int, default=None, help="只扫第 N 章")
    p_cl.add_argument("--file", default=None, help="扫指定正文文件（相对项目根或绝对路径）")
    p_cl.add_argument("--wordlist", default=None,
                      help="自定义词表（一行一词，# 注释，regex: 前缀支持正则）")
    p_wr = sub.add_parser("worldcheck", parents=[common],
                          help="世界规则闸（零 token 只读；查正文有没有写进设定里不存在的东西）")
    p_wr.add_argument("--chapter", type=int, default=None, help="只查第 N 章")
    p_wr.add_argument("--file", default=None, help="查指定正文文件（相对项目根或绝对路径）")
    p_se = sub.add_parser("setting-export", parents=[common],
                          help="设定导出（书 → 词条）：Obsidian 沙盒 / 兼容 Markdown 两种模式")
    p_se.add_argument("--dry-run", action="store_true", help="只报会写哪些文件，盘上零改动")
    p_se.add_argument("--mode", default=None, choices=["obsidian", "markdown"],
                      help="覆盖 config/export.yaml 的模式")
    p_se.add_argument("--dir", default=None,
                      help="覆盖输出目录（obsidian 模式=沙盒；markdown 模式=输出目录）")
    p_vi = sub.add_parser("vault-plan", parents=[common],
                          help="存量库盘点（只读）：哪些算资料 / 哪些重复 / 哪些同名冲突")
    p_vi.add_argument("--dir", default=None,
                      help="要盘点的目录（你的 Obsidian 库，或任意 Markdown 目录）")
    p_vc = sub.add_parser("vault-candidates", parents=[common],
                          help="存量资料 → 候选词条（零 token；默认只列不写）")
    p_vc.add_argument("--dir", default=None, help="资料目录（Obsidian 库或任意 Markdown 目录）")
    p_vc.add_argument("--write", action="store_true",
                      help="真写候选文件（落到沙盒/导出目录；默认只列）")
    p_vc.add_argument("--mode", default=None, choices=["obsidian", "markdown"],
                      help="落地模式（覆盖 config/export.yaml）")
    p_vc.add_argument("--out", default=None, help="覆盖落地目录")
    p_vc.add_argument("--classify", default="keyword", choices=["keyword", "model"],
                      help="分类方式：keyword=关键词（零 token，默认）/ model=模型判（每 30 份 1 次调用）")
    p_vc.add_argument("--batch-size", type=int, default=0,
                      help="按批导出（每批 N 条，分到 批次-01/… 并记台账）；0=不分批")
    p_vr = sub.add_parser("vault-review", parents=[common],
                          help="候选审核台账：列清单 / 改一条状态（通过·驳回）")
    p_vr.add_argument("--dir", default=None, help="候选导出目录（台账就在它下面）")
    p_vr.add_argument("--set", default=None, help="要改的那条：名称或来源路径")
    p_vr.add_argument("--status", default=None, choices=["待审", "已通过", "已驳回"],
                      help="改成这个状态")
    sub.add_parser("editrate", parents=[common],
                   help="人工改动率：AI 交稿后人改了多少（零 token 只读 history）")
    sub.add_parser("acceptance", parents=[common],
                   help="下一本书的验收参照线（OB35 §5.9 建议初值，只读汇总；"
                        "缺数据写未测，不冒充通过）")
    p_serve = sub.add_parser("serve", parents=[common], help="启动本地调试看板（零依赖）")
    p_serve.add_argument("--port", type=int, default=8766, help="端口（默认 8766）")
    p_test = sub.add_parser("test", parents=[common], help="统一测试运行器（跑 tests/ 下所有自定义测试）")
    p_test.add_argument("--pattern", default="test_*.py", help="测试文件匹配模式（默认 test_*.py）")
    p_test.add_argument("--verbose", action="store_true", help="显示每个测试的详细输出")
    p_test.add_argument("--jobs", type=int, default=0,
                        help="并行度（0=自动取 CPU 数，上限 12；1=完全串行，排查用）")
    p_api = sub.add_parser("api", parents=[common], help="只读转发 GET 到 nf_api")
    p_api.add_argument("path", help="如 /state、/health、/outline/trend、/costs/summary")
    p_api.add_argument("--port", type=int, default=API_PORT)
    p_wb = sub.add_parser("setting-writeback", parents=[common],
                          help="成品回写：查看批次状态 / 检查模板目录（只读；放行与审稿只在界面）")
    p_wb.add_argument("--batch", default="", help="只看某个批次")
    p_wb.add_argument("--templates", default="", help="检查这个模板目录里每份模板能否切槽")
    p_mc = sub.add_parser("model-check", parents=[common],
                          help="模型/供应商切换通道自检（换模型前跑，防切完哑火）")
    p_mc.add_argument("provider", nargs="?", default=None,
                      help="只检查某个 provider（省略则检查全部）")
    p_mc.add_argument("--live", action="store_true",
                      help="额外对每个在用模型发一次最小请求（默认不发，零 token）")
    p_hd = sub.add_parser("reconcile", parents=[common],
                          help="索引与实物对账（登记表声称的篇数/日期 vs 盘上实物；零 token 只读）")
    p_ho = sub.add_parser("handoff", parents=[common],
                          help="导出交接稿（第N章后；确定性拼装，零 token，可直接粘给任何模型）")
    p_ho.add_argument("--chapter", type=int, default=None,
                      help="“第几章之后”（默认取已写最大章号；0 = 开局稿）")
    p_ho.add_argument("--print", dest="print_body", action="store_true",
                      help="把交接稿正文也打到 stdout（默认只报路径与缺料）")
    p_pf = sub.add_parser("preflight", parents=[common],
                          help="空书预检：开写前逐项点名缺什么、去哪补（只读，不调模型）")
    p_ask = sub.add_parser("ask", parents=[common],
                           help="考据问答：只答这本书里写没写过，带章/行/原句；没写就说没写")
    p_ask.add_argument("question", nargs="+", help="要问的问题（整句，可带问号）")
    p_ask.add_argument("--max-mentions", type=int, default=12,
                       help="每条子问题最多列几处原文（默认 12）")
    p_ent = sub.add_parser("entities", parents=[common],
                           help="正文专名对账：哪些名字正文在用、设定/素材/口径里却没有")
    p_ent.add_argument("--chapter", type=int, default=None, help="只查第 N 章（默认全书）")
    p_ra = sub.add_parser("rewrite-audit", parents=[common],
                          help="改稿前后对比：从你删/改/加了什么，反推写作判据"
                               "（只读，不调模型；支持 .docx 与过程稿序列）")
    p_ra.add_argument("--before", help="改前：一个 .md/.txt/.docx 文件，或一个目录")
    p_ra.add_argument("--after", help="改后：一个 .md/.txt/.docx 文件，或一个目录")
    p_ra.add_argument("--series", default=None,
                      help="过程稿目录：逐轮对比 + 识别“下一轮回退”")
    p_ra.add_argument("--write-receipt", action="store_true",
                      help="把这次对比写成回执（仅显式要求时写；手改/导入自动写）")
    p_ra.add_argument("--name", default="", help="这轮对比的名字（写进报告抬头）")
    sub.add_parser("doc-audit", parents=[common],
                   help="设定集 + 大纲体检：同名说法不一/空字段/只有名字/时间线乱序/大纲里的人地"
                        "不在设定里（只读，不调模型）")
    p_punct = sub.add_parser("punct", parents=[common],
                             help="成品 docx 标点体检/清洗：默认 --check 只判会看错，"
                                  "--strict 才把混排可拆算脏")
    p_punct.add_argument("file", help="要处理的 .docx 路径")
    p_punct.add_argument("--check", action="store_true",
                         help="只体检不写盘；会看错/残留退出码 1")
    p_punct.add_argument("--strict", action="store_true",
                         help="严格体检：混排 run 未拆也算脏（CI/发版用）")
    p_punct.add_argument("--font", default=None, help="强制指定中文字体")
    p_punct.add_argument("--out", default=None,
                         help="输出路径（默认同目录 <名>（标点修订）.docx）")
    p_punct.add_argument("--no-font", action="store_true", help="只洗形态，不碰字体")
    p_punct.add_argument("--show-changes", action="store_true",
                         help="打印改写样例（最多 12 段）")
    p_anchor = sub.add_parser("anchors", parents=[common],
                              help="回归锚 / 作者原句锁定（P0-3 第一刀）：只读；"
                                   "有 issue 退出码 1，未配置明说未生效")
    p_anchor.add_argument("--chapter", type=int, default=None,
                          help="只查第 N 章（不给=全书）")
    p_prov = sub.add_parser("provenance", parents=[common],
                            help="逐句来源标签（P0-3 第二刀）：只读；"
                                 "读不出时退 1，不冒充全部未记录")
    p_prov.add_argument("--chapter", type=int, default=None,
                        help="只查第 N 章（不给=全书）")
    p_av = sub.add_parser("author-voice", parents=[common],
                          help="作者声纹（P1-1）：--build 从作者已确认文本重建；"
                               "--check 看逐章基线漂移；默认只看当前画像")
    p_av.add_argument("--build", action="store_true",
                      help="重建 data/style/author_voice.json")
    p_av.add_argument("--check", action="store_true",
                      help="生成后漂移报告（只报不改正文）")
    p_av.add_argument("--chapter", type=int, default=None,
                      help="只检查第 N 章（不给=全书）")
    p_ar2 = sub.add_parser("action-receipts", parents=[common],
                           help="P2-1 统一动作回执：最近的动作/操作者/hash/Δ/闸门")
    p_ar2.add_argument("--limit", type=int, default=20, help="显示最近 N 条")
    p_canon = sub.add_parser("canonical", parents=[common],
                             help="P2-1 canonical 清单：--build 重建 / --verify 核对是否 stale")
    p_canon.add_argument("--build", action="store_true", help="按当前正文重建清单")
    p_canon.add_argument("--verify", action="store_true", help="核对清单与盘上正文是否一致")
    p_sw = sub.add_parser("structure-warnings", parents=[common],
                          help="P2-2 结构预警：字数偏离/目标闭环/单轮大改/补丁配额；"
                               "--confirm ID 由作者确认后放行该章下一次写作")
    p_sw.add_argument("--chapter", type=int, default=None, help="只看第 N 章")
    p_sw.add_argument("--confirm", default=None, help="确认某条预警（写 confirmed 留痕）")
    p_sw.add_argument("--by", default="作者", help="确认人（默认 作者）")
    p_sw.add_argument("--note", default="", help="确认备注")
    p_rs = sub.add_parser("reader-stop", parents=[common],
                          help="P2-2 读者卡点推演：按段落停点分数排序（需作者确认，不改正文）")
    p_rs.add_argument("--chapter", type=int, default=None, help="只推演第 N 章")
    p_rs.add_argument("--top", type=int, default=8, help="每章最多列几条")
    p_rel = sub.add_parser("release-check", parents=[common],
                           help="发版前必跑：质量门 + 全量测试 + MCP 真机握手 + e2e 视觉验收 + 产物核验")
    p_rel.add_argument("--skip-e2e", action="store_true",
                       help="跳过视觉验收（它需要 playwright + 4 个空闲端口）")

    p_e2e = sub.add_parser("e2e", parents=[common],
                           help="界面真机验收：起服务→跑→收尾（不必跑整套 release-check）")
    p_e2e.add_argument("--only", default="all",
                       help="套件，逗号分隔：ux / metrics / discuss-ui / discuss-api（默认全部）")

    p_aud = sub.add_parser("audit", parents=[common],
                           help="功能—证据对账（账上说做了必须有证据；说没做的不许已存在）")
    p_aud.add_argument("--list", action="store_true", help="只列 todo / partial 条目与说明")
    p_aud.add_argument("--gaps", action="store_true", help="只列 partial（有一半的）")
    p_aud.add_argument("--quiet", action="store_true", help="只输出合计，不逐条列证据")

    args = ap.parse_args(argv)
    root = Path(args.root).resolve() if getattr(args, "root", None) else DEFAULT_ROOT
    as_json = bool(getattr(args, "json", False))

    # ---- 项目根存在性校验（2026-10-11 工单 P0-3，与 nf_api 同款）----
    # 不拦的后果同 nf_api：后面每条子命令都在不存在的根上"成功"返回空数据，
    # 看起来像"这本书没数据"，真因却是根不对。
    if not root.is_dir():
        _src = "--root 参数" if getattr(args, "root", None) else "默认（脚本所在项目）"
        if as_json:
            print(json.dumps({"ok": False, "error": "项目根不存在",
                              "root": str(root), "source": _src}, ensure_ascii=False))
        else:
            print(f"[nfctl] 项目根不存在：{root}（来源：{_src}）")
            print("[nfctl] 处置：检查 --root 是否拼错/盘符未挂载；去掉 --root 则回到脚本自带项目根。")
        return 2

    if args.cmd == "status":
        data = collect_status(root)
        print(json.dumps(data, ensure_ascii=False, indent=2) if as_json else render_status(data))
        return 0

    if args.cmd == "beat":
        # 执行方报一步（2026-11-11，“过程可见”）：界面读的就是它。
        # 放在 nfctl 而不是另起脚本 —— 执行方只该记一个入口。
        from utils import activity as _act
        e = _act.beat(root, args.kind, args.target, note=args.note)
        print("[nfctl] 已记一步：%s · %s（%s）"
              % (_act.KIND_LABEL.get(e.get("kind"), e.get("kind")),
                 e.get("target"), e.get("at")))
        return 0

    if args.cmd == "beat-status":
        from utils import activity as _act
        st = _act.status(root)
        print(json.dumps(st, ensure_ascii=False, indent=2) if as_json else st.get("summary", ""))
        return 0

    if args.cmd == "products":
        # 产物闸（2026-11-12）：a) 看有哪些版本在等作者点头；b) 把**升级前就有的**
        # 正式产物搬进候选区。adopt 刻意不自动批准 —— 自动批准等于这把锁是假的。
        from utils import product_gate as _pg
        stages = [args.stage] if args.stage else sorted(_pg.REGISTERED_STAGES)
        if args.action == "list":
            rows = []
            for s in stages:
                for rel in _pg.product_rels(root, s):
                    st = _pg.status(root, s, rel)
                    if st["state"] == "no_pending":
                        continue
                    rows.append({"stage": s, "label": _pg.stage_label(s), "rel": rel,
                                 "state": st["state"], "why": st["why"]})
            if as_json:
                print(json.dumps({"ok": True, "items": rows}, ensure_ascii=False, indent=2))
            elif rows:
                for r in rows:
                    print("阶段%d %s · %s · %s" % (r["stage"], r["label"], r["rel"], r["state"]))
                    print("   " + r["why"])
            else:
                print("[nfctl] 没有等作者批准的版本。")
            return 0
        moved, skipped = [], []
        for s in stages:
            for rel in _pg.formal_rels(root, s):
                if _pg.pending_path(root, s, rel).exists():
                    skipped.append((s, rel))
                    continue
                ok, msg, _info = _pg.import_legacy(root, s, rel)
                (moved if ok else skipped).append((s, rel))
                if not ok:
                    print("[nfctl] 跳过 %s：%s" % (rel, msg))
        print("[nfctl] 已搬进候选区 %d 份；已有候选、跳过 %d 份" % (len(moved), len(skipped)))
        for s, rel in moved[:20]:
            print("  · 阶段%d %s" % (s, rel))
        if len(moved) > 20:
            print("  · …还有 %d 份" % (len(moved) - 20))
        print("[nfctl] 它们**还没被批准**：去界面“审稿 → 等你点头的版本”逐份批；"
              "批完重跑流水线才会被采用。")
        return 0

    if args.cmd == "questions":
        # 要作者定的事（2026-11-12，问题总账第 6 条）：这里只读 + 生成。
        # **不给 answer 子命令**：作答是作者的判断，只走界面（agent 调会 403）。
        from utils import ask as _ask
        if args.action == "refresh":
            added, skipped = _ask.collect_structure_questions(root)
            print("[nfctl] 结构指标 → 问题：新增 %d / 已在清单 %d" % (added, skipped))
        items = _ask.open_items(root)
        if as_json:
            print(json.dumps({"items": items, "counts": _ask.summary(root)},
                             ensure_ascii=False, indent=2))
        elif not items:
            print("[nfctl] 没有要作者定的事。")
        else:
            for q in items:
                where = ("阶段%s" % q.get("stage")) if q.get("stage") else "—"
                if q.get("chapter"):
                    where += " 第%s章" % q.get("chapter")
                print("· [%s] %s" % (where, q.get("question")))
                if q.get("why"):
                    print("   依据：%s" % q.get("why"))
                print("   选项：%s（默认 %s）"
                      % (" / ".join("%s=%s" % (o.get("value"), o.get("label"))
                                    for o in (q.get("options") or [])),
                         q.get("default")))
            print("[nfctl] 作答只归界面（顶栏“要你定的事”）；agent 调 /ask/answer 会 403。")
        return 0

    if args.cmd == "check":
        data = collect_check(root)
        print(json.dumps(data, ensure_ascii=False, indent=2) if as_json else render_check(data))
        # 2026-11-20：原来恒 return 0 —— 于是“阻塞项: 直角引号 / 界面文案无黑话”
        # 只是屏幕上的一行字，机器看不见、CI 也不会红。工具能判红就必须能退出码红，
        # 否则“门”只是装饰（这一条是加界面文案门时用探针实测出来的）。
        return 1 if data.get("blocking") else 0

    if args.cmd == "doctor":
        data = collect_doctor(root)
        print(json.dumps(data, ensure_ascii=False, indent=2) if as_json else render_doctor(data))
        return 0

    if args.cmd == "homo":
        data = collect_homogeneity(root)
        print(json.dumps(data, ensure_ascii=False, indent=2) if as_json
              else render_homogeneity(data))
        return 0

    if args.cmd == "cliche":
        data = collect_cliche(root, chapter=args.chapter, file=args.file,
                              wordlist=args.wordlist)
        print(json.dumps(data, ensure_ascii=False, indent=2) if as_json
              else render_cliche(data))
        return 0

    if args.cmd == "worldcheck":
        # 世界规则闸（2026-12-05）：作者原话“很多很浅显的问题都靠我骂，AI 自己根本抓不出来”。
        # 查的是“设定里没有的东西被写进正文”——配给制里写外包、货币废除了写工资。
        # 零 token、只报不改；命中 error 级规则时退出码 1（能当闸门用）。
        from utils.world_rules import format_report, scan_book, scan_chapter, scan_text
        if args.file:
            p = Path(args.file)
            if not p.is_absolute():
                p = root / args.file
            from utils.world_rules import load_rules
            loaded = load_rules(root)
            rep = scan_text(p.read_text(encoding="utf-8", errors="replace"), loaded["rules"])
            rep.update({"file": str(p), "rules_source": loaded["source"],
                        "rules_error": loaded["error"],
                        "rule_count": len(loaded["rules"]), "status": "ok",
                        "chapter": 0})
            data = rep
        elif args.chapter:
            data = scan_chapter(int(args.chapter), root)
        else:
            data = scan_book(root)
        print(json.dumps(data, ensure_ascii=False, indent=2) if as_json
              else format_report(data))
        return 1 if int(data.get("errors") or 0) > 0 else 0

    if args.cmd == "setting-export":
        # 设定导出（2026-12-05）：书 → 词条。两种模式，路径都由作者定。
        # 默认 --dry-run 语义在这里**不默认**：不带 --dry-run 才真写（与其它命令一致）。
        # A 模式（obsidian）只写沙盒，库本体一个字节都不动；沙盒配到库外会被拒。
        from utils.setting_export import export_setting, format_report
        data = export_setting(root, dry_run=bool(args.dry_run),
                              mode=args.mode, out_dir=args.dir)
        print(json.dumps(data, ensure_ascii=False, indent=2) if as_json
              else format_report(data))
        if (data.get("target") or {}).get("error") or data.get("error"):
            return 2
        return 0

    if args.cmd == "vault-plan":
        # 存量库盘点（2026-12-05）：只读清单，一个字节都不写。
        from utils.vault_inventory import format_report, plan
        if not args.dir:
            print("缺 --dir：要盘点的目录（你的 Obsidian 库，或任意 Markdown 目录）。\n"
                  "这一条只读，不会改你的库。")
            return 2
        d = plan(args.dir)
        print(json.dumps(d, ensure_ascii=False, indent=2) if as_json
              else format_report(d))
        return 0

    if args.cmd == "vault-candidates":
        # 存量资料 → 候选词条（2026-12-05）：零 token；默认只列，--write 才落地。
        # 落地走 setting_export 的同一套口径（沙盒 / 导出目录），不新开第二条写盘路径。
        from utils.setting_export import resolve_target
        from utils.vault_candidates import format_report as _vcf, write_candidates
        if not args.dir:
            print("缺 --dir：要整理的资料目录（Obsidian 库或任意 Markdown 目录）。")
            return 2
        tgt = resolve_target(root, mode=args.mode, out_dir=args.out)
        _cm = None
        if args.classify == "model":
            # 作者问卷 Q2=B：暂时让模型分类（每 30 份 1 次调用）；判过的会在候选里标明。
            from utils.vault_candidates import model_classifier
            _cm = model_classifier(root)
        res = write_candidates(args.dir, tgt, dry_run=not args.write, classify_model=_cm,
                               batch_size=args.batch_size)
        print(json.dumps(res, ensure_ascii=False, indent=2) if as_json
              else _vcf(res))
        if res.get("error"):
            return 2
        return 0

    if args.cmd == "vault-review":
        # 候选审核台账（2026-12-05）：列清单或改一条状态。台账在导出目录里。
        from utils.vault_review import format_report, set_status, summary
        if not args.dir:
            print("缺 --dir：候选导出目录（台账 候选清单.json 就在它下面）。")
            return 2
        if args.set:
            if not args.status:
                print("改状态要同时给 --status（待审 / 已通过 / 已驳回）。")
                return 2
            r = set_status(args.dir, args.set, args.status)
            print(json.dumps(r, ensure_ascii=False, indent=2) if as_json
                  else ("已改为 %s：%s" % (r["item"]["status"], r["item"]["name"])
                        if r.get("ok") else "没改：%s" % r.get("error")))
            return 0 if r.get("ok") else 2
        s = summary(target_dir=args.dir)
        print(json.dumps(s, ensure_ascii=False, indent=2) if as_json
              else format_report(s))
        return 0

    if args.cmd == "editrate":
        # 人工改动率（2026-11-28）：零 token，只读 data/chapters/history。
        # 口径的唯一实现在 scripts/human_edit_rate.py，这里只做转发。
        # 注意用本函数里的局部 `root`（不是全局 ROOT —— nfctl 没有那个名字）。
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import human_edit_rate as _her
        rep = _her.collect(root)
        print(json.dumps(rep, ensure_ascii=False, indent=2) if as_json
              else _her.render_text(rep))
        return 0

    if args.cmd == "acceptance":
        # 验收参照线（2026-12-31，问卷 1231 N2=A：OB35 §5.9 建议初值全采纳）。
        # 唯一实现在 utils/acceptance_line.py；这里只做转发。
        from utils.acceptance_line import collect as _acc_collect
        from utils.acceptance_line import render_text as _acc_render
        data = _acc_collect(root)
        print(json.dumps(data, ensure_ascii=False, indent=2) if as_json else _acc_render(data))
        return 0 if data.get("ok") else 1

    if args.cmd == "handoff":
        from utils import handoff as _ho
        data = _ho.export(chapter=args.chapter, root=root)
        if as_json:
            payload = {k: v for k, v in data.items() if k != "text"}
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            print("[handoff] 已导出：%s" % data["path"])
            print("[handoff] 交接给下一棒：第 %d 章（已写到第 %d 章）"
                  % (data["next_chapter"], data["chapter"]))
            if data["problems"]:
                print("[handoff] 缺料（接手方会看到明说的空段，不是编造的内容）：")
                for p in data["problems"]:
                    print("  - %s" % p)
            else:
                print("[handoff] 数据齐全（设定/伏笔/摘要/下一章大纲都在稿）")
            if args.print_body:
                print("\n" + "=" * 62)
                print(data["text"])
        return 0

    if args.cmd == "preflight":
        # 空书预检（2026-12-06）：作者原话“下一步缺什么、去哪补”——
        # 只报“未完成”不构成下一步动作，所以每一项都必须带 fix。
        from utils.preflight import collect as _collect_preflight
        from utils.preflight import render_report as _render_preflight
        data = _collect_preflight(root)
        print(json.dumps(data, ensure_ascii=False, indent=2) if as_json
              else _render_preflight(data))
        # 必须补的项没补上 → 退出码 1：能当“开工前闸”用，不必解析文本。
        return 0 if data["ok"] else 1

    if args.cmd == "ask":
        # 考据问答（2026-12-06）：作者原话“它大概会炸，而且在小说里都是乱写的” ——
        # 这里只从本书取原文，写没写都以章/行/原句为准；没写就说没写。
        from utils.canon_qa import ask as _ask_canon
        from utils.canon_qa import render as _render_canon
        q = " ".join(args.question).strip()
        data = _ask_canon(q, root=root, max_mentions=args.max_mentions)
        print(json.dumps(data, ensure_ascii=False, indent=2) if as_json
              else _render_canon(data))
        # 有原文支撑 → 0；书里没这个对象 / 这件事实没写 → 1（能当“别编”的闸）
        return 0 if data["verdict"] in ("grounded", "partial") else 1

    if args.cmd == "entities":
        # 正文专名对账（2026-12-06）：作者原话“在小说里都是乱写的，会和既往设定冲突” ——
        # 正文自己冒出来的名字如果没进设定集，下一章就会和它打架。这里只报不改。
        from utils.canon_qa import entity_drift, render_entity_drift
        data = entity_drift(root, chapter=args.chapter)
        print(json.dumps(data, ensure_ascii=False, indent=2) if as_json
              else render_entity_drift(data))
        # 有未登记专名 → 1（能当闸用）；没有正文 → 2（不是“通过”）。
        if data["verdict"] == "no_text":
            return 2
        return 1 if data["verdict"] == "unregistered" else 0

    if args.cmd == "rewrite-audit":
        # 改稿前后对比（2026-12-06）：作者原话“改完进行前后对比，马上有这四条判据”。
        # 判据来自**作者自己的删改**，不是我们凭口味定的；只读、不写盘。
        from utils.rewrite_audit import audit as _audit_rw
        from utils.rewrite_audit import read_source as _read_rw
        from utils.rewrite_audit import render as _render_rw
        if args.series:
            from utils.rewrite_audit import audit_series as _series_rw
            from utils.rewrite_audit import render_series as _render_series
            try:
                data = _series_rw(args.series, name=args.name)
            except (ValueError, OSError) as exc:
                print(json.dumps({"ok": False, "error": str(exc)},
                                 ensure_ascii=False)
                      if as_json else "[rewrite-audit] 读不了：%s" % exc)
                return 2
            print(json.dumps(data, ensure_ascii=False, indent=2) if as_json
                  else _render_series(data))
            return 0 if data.get("ok") else 1
        if not args.before or not args.after:
            print(json.dumps({"ok": False,
                              "error": "before 与 after 都要给（或给 --series）"},
                             ensure_ascii=False)
                  if as_json else "[rewrite-audit] before 与 after 都要给（或给 --series）")
            return 2
        try:
            before_text, before_files = _read_rw(args.before)
            after_text, after_files = _read_rw(args.after)
        except ValueError as exc:
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)
                  if as_json else "[rewrite-audit] 读不了：%s" % exc)
            return 2
        data = _audit_rw(before_text, after_text, name=args.name)
        data["files"] = {"before": before_files, "after": after_files}
        if args.write_receipt:
            try:
                from utils.rewrite_audit import write_receipt as _write_rcp
                _rp, _rc = _write_rcp(root, data, source="CLI rewrite-audit",
                                      name=args.name)
                data["receipt"] = str(_rp)
            except Exception as exc:                           # noqa: BLE001
                data["receipt_error"] = "%s: %s" % (type(exc).__name__, exc)
        print(json.dumps(data, ensure_ascii=False, indent=2) if as_json
              else _render_rw(data))
        return 0

    if args.cmd == "doc-audit":
        # 设定集 + 大纲体检（2026-12-06）：只读，命中必须带“文件 + 条目 + 原句”。
        from utils.doc_audit import collect as _collect_doc_audit
        from utils.doc_audit import render_report as _render_doc_audit
        data = _collect_doc_audit(root)
        print(json.dumps(data, ensure_ascii=False, indent=2) if as_json
              else _render_doc_audit(data))
        # error 级命中 → 退出码 1；warn/info 不算红（不拿“疑似”当判决）。
        return 0 if not data["counts"]["error"] else 1

    if args.cmd == "punct":
        # 成品 docx 标点体检/清洗（2026-12-29）：转发唯一实现 utils.docx_punct.main，
        # 不在 nfctl 里复制规则；--check 默认只判“会看错”，--strict 才算混排可拆。
        from utils.docx_punct import main as _docx_punct_main
        _argv = [args.file]
        if args.check:
            _argv.append("--check")
        if args.strict:
            _argv.append("--strict")
        if args.font:
            _argv += ["--font", args.font]
        if args.out:
            _argv += ["--out", args.out]
        if args.no_font:
            _argv.append("--no-font")
        if args.show_changes:
            _argv.append("--show-changes")
        return _docx_punct_main(_argv)

    if args.cmd == "anchors":
        # 回归锚 / 作者原句锁定（P0-3 第一刀，2026-12-30）：与导出前闸 / 收尾闸
        # 共用 utils.anchor_guard 这一把尺；只读，不写盘。
        from utils import anchor_guard as _anchor
        data = (_anchor.check_chapter(root, args.chapter)
                if args.chapter else _anchor.check_book(root))
        if as_json:
            print(json.dumps(data, ensure_ascii=False, indent=2))
        else:
            print(_anchor.summary(data))
            for it in data.get("issues") or []:
                print("  ✗ [%s] %s" % (it.get("code") or "", it.get("detail") or ""))
            for w in data.get("warnings") or []:
                print("  ⚠ " + str(w))
        if not data.get("active"):
            return 0          # 未生效：不算红，但上面已明说“不是通过”
        return 0 if data.get("ok") else 1

    if args.cmd == "provenance":
        # 逐句来源标签（P0-3 第二刀，2026-12-30）：只读，不写盘、不调模型。
        from utils import provenance as _prov
        data = (_prov.summarize(str(root), args.chapter)
                if args.chapter else _prov.summarize_book(str(root)))
        if as_json:
            print(json.dumps(data, ensure_ascii=False, indent=2))
        else:
            print(_prov.render(data))
        return 0 if data.get("ok") else 1

    if args.cmd == "author-voice":
        # 作者声纹（P1-1，2026-12-30）：读口 / 重建 / 漂移；零 token，不改正文。
        from utils import author_voice as _av
        _prof = _av.load(str(root))
        if args.build:
            _prof = _av.build_and_save(str(root))
        if args.check:
            if args.chapter:
                from utils import anchor_guard as _ag
                _text, _layer = _ag.chapter_text(root, args.chapter)
                data = _av.analyze_drift(str(root), _text, chapter=args.chapter,
                                         profile=_prof)
                data["layer"] = _layer
            else:
                data = _av.report_book(str(root))
        elif args.build or args.chapter:
            data = _av.analyze_drift(str(root), "", chapter=args.chapter,
                                     profile=_prof) if args.chapter else _prof
        else:
            data = _prof
        if as_json:
            print(json.dumps(data, ensure_ascii=False, indent=2))
        elif args.check:
            if not data.get("active"):
                print("作者声纹漂移：未生效 —— " + str(
                    data.get("reason") or data.get("error") or "无作者已确认文本"))
            elif args.chapter:
                print("作者声纹漂移：第 %s 章（%s）" % (data.get("chapter"),
                                                     data.get("layer") or "?"))
                for d in data.get("drift") or []:
                    print("  %s %s：基线 %.3f → 本文 %.3f（%+.0f%%）%s"
                          % ("超" if d.get("over") else "  ", d.get("label"),
                             d.get("baseline") or 0, d.get("actual") or 0,
                             float(d.get("rel") or 0) * 100,
                             " ←" if d.get("over") else ""))
                if data.get("template_6grams"):
                    print("  6-gram 复读：" + "、".join(
                        "%s×%d" % (x["gram"], x["count"])
                        for x in data["template_6grams"][:5]))
                if data.get("cautious_over"):
                    print("  慎用词超基线：" + "、".join(
                        "%s×%d" % (x["word"], x["count"])
                        for x in data["cautious_over"][:5]))
                if (data.get("ai_voice") or {}).get("suspect"):
                    print("  AI 腔基线：疑似 —— " + str(
                        (data["ai_voice"] or {}).get("verdict") or ""))
            else:
                print("作者声纹漂移：超基线章 %d / 共 %d 章"
                      % (data.get("over_count") or 0, len(data.get("chapters") or [])))
                for ch in data.get("chapters") or []:
                    flags = []
                    if ch.get("over"):
                        flags.append("维度:" + ",".join(ch["over"]))
                    if ch.get("template_6grams"):
                        flags.append("6gram×%d" % len(ch["template_6grams"]))
                    if ch.get("cautious_over"):
                        flags.append("慎用词×%d" % len(ch["cautious_over"]))
                    if ch.get("ai_voice_suspect"):
                        flags.append("ai_voice疑似")
                    print("  第 %s 章 %s" % (ch.get("chapter"),
                                          "；".join(flags) or "无超基线项"))
        else:
            print(_av.render(_prof))
        return 0 if data.get("ok") else 1

    if args.cmd == "action-receipts":
        from utils import action_receipt as _ar
        data = _ar.list_receipts(str(root), limit=args.limit)
        if as_json:
            print(json.dumps(data, ensure_ascii=False, indent=2))
        else:
            print(_ar.render(data.get("receipts") or []))
        return 0 if data.get("ok") else 1

    if args.cmd == "canonical":
        from utils import canonical_doc as _cd
        if args.build:
            _p, _m = _cd.write_manifest(str(root))
            data = {"ok": True, "path": str(_p), "manifest": _m}
        elif args.verify:
            data = _cd.verify(str(root))
        else:
            _l = _cd.load_manifest(str(root))
            data = {"ok": _l.get("ok"), "exists": _l.get("exists"),
                    "error": _l.get("error"), "manifest": _l.get("manifest")}
            if not _l.get("exists"):
                data["note"] = "清单尚未构建（--build）"
        if as_json:
            print(json.dumps(data, ensure_ascii=False, indent=2))
        elif args.verify:
            print("canonical 核对：%s（改 %d / 缺 %d / 多 %d）"
                  % (data.get("state") or data.get("error"),
                     len(data.get("changed") or []), len(data.get("missing") or []),
                     len(data.get("extra") or [])))
        elif args.build:
            print(_cd.render(data.get("manifest") or {}))
        else:
            if data.get("manifest"):
                print(_cd.render(data["manifest"]))
            else:
                print("canonical：%s" % (data.get("note") or data.get("error") or "不存在"))
        return 0 if data.get("ok") and data.get("state") != "stale" else 1

    if args.cmd == "structure-warnings":
        from utils import structure_warning as _sw
        if args.confirm:
            _ok, _res = _sw.confirm(str(root), args.confirm, by=args.by, note=args.note)
            data = {"ok": _ok, "result": _res if isinstance(_res, dict) else _res}
            if as_json:
                print(json.dumps(data, ensure_ascii=False, indent=2))
            else:
                print("结构预警确认：%s%s" % (
                    "已确认" if _ok else "失败",
                    "" if _ok else " —— " + str(_res)))
            return 0 if _ok else 1
        data = _sw.report(str(root), chapter=args.chapter)
        if as_json:
            print(json.dumps(data, ensure_ascii=False, indent=2))
        else:
            print(_sw.render(data))
        return 0 if data.get("ok") else 1

    if args.cmd == "reader-stop":
        from utils import reader_stop as _rs
        if args.chapter:
            data = _rs.predict_book(str(root), chapters=[args.chapter], top=args.top)
        else:
            data = _rs.predict_book(str(root), top=args.top)
        if as_json:
            print(json.dumps(data, ensure_ascii=False, indent=2))
        else:
            print(_rs.render(data))
        return 0 if data.get("ok") else 1

    if args.cmd == "reconcile":
        from utils.index_reconcile import reconcile
        proj = _read_yaml(root / "config" / "project.yaml", {}) or {}
        scraps_rel = ((proj.get("materials") or {}).get("scraps_dir")
                      or "materials/original_scraps")
        data = reconcile(root, [("raw", "materials/raw"), ("scraps", scraps_rel)])
        print(json.dumps(data, ensure_ascii=False, indent=2) if as_json
              else render_reconcile(data))
        # 不一致 → 退出码 1：Agent 能据此判断“素材没齐”，不必自己解析文本。
        return 0 if data["verdict"] != "mismatch" else 1

    if args.cmd == "setting-writeback":
        from utils import setting_writeback as wb
        if args.templates:
            from pathlib import Path as _P
            tdir = _P(args.templates)
            rows = []
            for name in wb.list_template_files(tdir):
                try:
                    tpl, sha = wb.load_template(tdir, name)
                    rows.append({"name": name, "ok": True, "slots": len(tpl["slots"]),
                                 "sha256": sha})
                except Exception as e:                  # noqa: BLE001
                    rows.append({"name": name, "ok": False, "error": str(e)})
            out = {"ok": bool(rows) and all(x["ok"] for x in rows),
                   "template_dir": str(tdir), "templates": rows}
            if as_json:
                print(json.dumps(out, ensure_ascii=False, indent=2))
            else:
                print("[setting-writeback] 模板目录：" + str(tdir))
                if not rows:
                    print("  没有找到 .md 模板")
                for x in rows:
                    print(("  ✅ " if x["ok"] else "  ❌ ") + x["name"]
                          + ((" 槽位 %d" % x["slots"]) if x.get("ok") else "  " + x.get("error", "")))
            return 0 if out["ok"] else 1
        data = wb.state(root, args.batch or "")
        if as_json:
            print(json.dumps(data, ensure_ascii=False, indent=2))
        else:
            print("[setting-writeback] 批次 %d 个" % len(data.get("batches") or []))
            for b in data.get("batches") or []:
                c = b.get("counts") or {}
                print("  %s  《%s》  已放行=%s  待审 %d / 已通过 %d / 已驳回 %d"
                      % (b["batch_id"], b.get("book"), b.get("released"),
                         c.get("pending", 0), c.get("approved", 0), c.get("rejected", 0)))
        return 0

    if args.cmd == "test":
        data = run_tests(root, pattern=args.pattern, verbose=args.verbose,
                         jobs=getattr(args, "jobs", 0))
        print(json.dumps(data, ensure_ascii=False, indent=2) if as_json else render_test_results(data))
        # 2026-11-28：not_run（安装态无 tests/、--pattern 匹配不到）**不算通过**。
        # 原来 total=0/failed=0 就退 0 —— "一个用例都没跑"被机器读成"全绿"，
        # 安装包验收因此可以毫无测试地宣称通过。
        if data.get("not_run"):
            return 2
        return 0 if data["failed"] == 0 else 1

    if args.cmd == "model-check":
        data = collect_model_check(root, provider=args.provider, live=args.live)
        print(json.dumps(data, ensure_ascii=False, indent=2) if as_json
              else render_model_check(data))
        return 0 if data["ok"] else 1

    if args.cmd == "serve":
        start_serve(root, port=args.port)
        return 0

    if args.cmd == "audit":
        # 功能—证据对账（2026-11-19）：实现只有一份，在 scripts/feature_audit.py。
        # 为什么要有：账本和代码分叉过一次，7 条里 5 条把“已做”记成“没做”，
        # 于是每次盘点都从假账推剩余量。这里只负责转发。
        import subprocess
        cmd = [sys.executable, str(root / "scripts" / "feature_audit.py")]
        if getattr(args, "list", False):
            cmd.append("--list")
        if getattr(args, "gaps", False):
            cmd.append("--gaps")
        if getattr(args, "quiet", False):
            cmd.append("--quiet")
        return subprocess.call(cmd, cwd=str(root))

    if args.cmd == "e2e":
        # 界面真机验收的公共入口（2026-11-17）：实现只有一份 —— tests/e2e/run_all.py。
        # nfctl 只负责挑解释器并原样转发，不再自己 spawn 服务（两份实现必分叉）。
        import subprocess
        py = root / ".venv" / "Scripts" / "python.exe"
        if not py.exists():
            py = Path(sys.executable)
        cmd = [str(py), str(root / "tests" / "e2e" / "run_all.py")]
        if args.only and args.only not in ("all", "全部"):
            cmd += ["--only", args.only]
        rc = subprocess.call(cmd, cwd=str(root))
        return rc

    if args.cmd == "release-check":
        data = release_check(root, skip_e2e=args.skip_e2e)
        print(json.dumps(data, ensure_ascii=False, indent=2) if as_json
              else render_release_check(data))
        return 0 if data["ok"] else 1
    if args.cmd == "api":
        if not args.path.startswith("/"):
            print("路径需以 / 开头，例如 /state", file=sys.stderr)
            return 1
        ok, payload = _api_get(args.path, args.port)
        if not ok and not _api_running(args.port):
            msg = ("nf_api 未在 127.0.0.1:%s 运行（如需 /state、/outline/trend 等实时数据，"
                   "先起服务：.venv/Scripts/python.exe scripts/nf_api.py）") % args.port
            print(json.dumps({"ok": False, "error": msg}, ensure_ascii=False, indent=2) if as_json else msg)
            return 2
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0 if ok else 1

    return 1


if __name__ == "__main__":
    sys.exit(main())
