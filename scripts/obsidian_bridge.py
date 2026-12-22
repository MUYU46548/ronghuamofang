# -*- coding: utf-8 -*-
"""Obsidian 知识库联动桥（只读 + 沙盒写入）。

设计原则：
- Vault 本体只读——所有产物写入沙盒（默认项目内 `data/state/obsidian_sandbox/`，
  可在 `config/system.yaml` 的 `obsidian.sandbox_dir` 指到你自己库内的收件目录）
- frontmatter 是唯一事实源；文件名 stem 仅作 fallback
- locked 条目不可违逆（写作时必须遵循）
- 新角色自动标记为 candidate，供 obsidian_postprocess 生成设定草稿

功能：
1. scan_vault() — 扫描 Obsidian vault，建立结构化索引
2. inject_context() — 为写作阶段注入相关词条
3. check_consistency() — 检查写作产物是否偏离正典
4. write_sandbox() — 写入沙盒（只读原稿，只写沙盒）

配置（config/system.yaml 的 obsidian 节点，支持 system.local.yaml 本地覆盖）：
- sandbox_dir: 沙盒目录（唯一可写位置）；留空 → 回落项目内 data/state/obsidian_sandbox/
- vault_path: vault 路径（用户本地知识库；留空 = 未启用联动）
- path_traversal_guard: 路径遍历防护（默认开）
- vault_dirs: 目录映射五键（characters/locations/factions/concepts/timeline，
  默认=通用虚构布局；每人真实结构在 system.local.yaml 覆盖——A1 配置化）
- skip_dirs: 跳过目录（默认通用四项；私人项走本地覆盖）
"""

import re
import json
from pathlib import Path
from datetime import datetime

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from utils.file_io import read_text, write_text
# locked 语义与别名根名的**唯一实现**在 setting_schema（不在本文件重写一份）。
# obsidian 节配置读取（含 system.local.yaml 本地覆盖，拍板③“手动指定”载体）
# 也**单源**在 setting_schema——本文件不自持副本，防两处漂移（A1 修复）。
from utils.setting_schema import (
    base_name, is_locked, is_character, is_uninjectable,
    load_obsidian_config, get_vault_dirs, get_skip_dirs,
    reset_obsidian_config_cache,
)

# 默认配置（被 config/system.yaml 的 obsidian 节点覆盖）
# 刻意**不设**任何用户本机绝对路径：vault 未配置时视为“未启用联动”，
# 沙盒未配置时回落到项目内目录，保证开箱即用且不泄露任何私人路径。
DEFAULT_VAULT_PATH = ""
DEFAULT_SANDBOX_DIR = "data/state/obsidian_sandbox"


def _load_obsidian_config():
    """加载 Obsidian 配置（system.yaml + system.local.yaml 键级覆盖，单源转发）。

    实现在 utils.setting_schema.load_obsidian_config。配置文件变更后
    应调 _reload_config()（其内部会清 setting_schema 的配置缓存）。
    """
    return load_obsidian_config()


def get_vault_path():
    """获取 vault 路径（未配置时为 None）。

    未配置（空）时返回 None —— 调用方应视为“未启用 Obsidian 联动”，
    而不是回落到某个写死的本机路径（那会让其他用户开箱即失败）。

    注意：**不要**返回 `Path("")` —— 它 str() 后是 `"."`（当前目录），
    会让“是否已配置”的判断永远为真，从而把未启用误判为已启用。
    """
    cfg = _load_obsidian_config()
    raw = (cfg.get("vault_path") or DEFAULT_VAULT_PATH or "").strip()
    return Path(raw) if raw else None


def get_sandbox_dir():
    """获取沙盒目录（唯一可写位置）。

    未配置时回落项目内 data/state/obsidian_sandbox/ —— 开箱即用，
    有配置则用配置（支持绝对路径或相对项目根的路径）。
    """
    cfg = _load_obsidian_config()
    raw = (cfg.get("sandbox_dir") or DEFAULT_SANDBOX_DIR or "").strip()
    return Path(raw) if raw else Path(DEFAULT_SANDBOX_DIR)


def is_vault_configured():
    """vault 是否已配置（联动功能的总开关）。"""
    return get_vault_path() is not None


# ---- 扫描状态三态（2026-11-05，试跑 P2-4）------------------------------------
# 病：每跑一次阶段 2/4 就打三条 `未指定 xxx 目录` + 一条 `vault 已启用但扫描结果全空`，
# 用户以为坏了。根因是把"没配"（正常）和"配错"（真故障）说成同一句警告。
#
# 三态（判据只有这一处，日志与界面都取它）：
#   disabled     vault 路径都没填 → **完全静默**（不用 Obsidian 联动是合法选择）
#   unconfigured vault 填了、五类目录都没填 → 提示一次"本轮不注入，在哪配"
#   mismatch     配了目录但一条都扫不出来 → 真正的配置不匹配，要说清改哪一项
#   ok           扫到了东西
VAULT_STATES = ("disabled", "unconfigured", "mismatch", "ok")

_WARNED = set()


def _warn_once(tag, msg):
    """同一进程内同类警告只打一次 —— 40 章跑下来不该刷 40 遍。"""
    if tag in _WARNED:
        return
    _WARNED.add(tag)
    print(msg)


def vault_dirs_state():
    """只看配置的静态状态：disabled / unconfigured / configured。"""
    if get_vault_path() is None:
        return "disabled"
    vd = get_vault_dirs()
    return "configured" if any(str(v or "").strip() for v in vd.values()) else "unconfigured"


def scan_vault_preview(vault_path=None):
    """扫描面预览：vault 顶层目录清单 + 各自 .md 数 + 是否被排除。

    给 GUI“知识库扫描”用 —— 用户看到自己的库长什么样、哪些被排除了，
    勾掉不要的再保存。

    **通用性铁律（2026-10-24 定）**：本函数只回答"你库里有哪些目录、各多少篇、
    哪些没被收进检索"，**代码里不出现任何具体目录名**。曾经的错误做法是把某个
    真实库的目录结构（编号前缀 / 沙盒名 / 索引页约定）当成"典型结构"写进代码与
    测试 —— 那只对一个用户成立，换个库全部失效且没有任何报错。

    Returns:
        dict: {
            "vault_path": str | None, "configured": bool,
            "top_dirs": [{"name", "files", "excluded", "partial",
                          "nested_skip"}...],  # 按文件数降序
            "root_files": int,        # 直接躺在 vault 根下的 .md
            "scanned": int,           # 未被排除的篇数（真进检索的）
            "total": int,             # 全部（含被排除）
            "skip_dirs": [...],       # 当前生效的完整跳过集合
            "user_skip_dirs": [...],  # 用户自己追加的（区别于随包默认项）
        }

    `excluded` 只表示**这个顶层目录本身**在跳过集合里（整棵子树都不读）；
    只是子目录被按名字排除时，顶层目录 `excluded=False` 且 `partial=True`，
    `nested_skip` 列出命中的子目录名。旧实现把“任一子孙被排除”也算成顶层被排除，
    界面据此保存会把整个顶层目录写进排除项 —— 用户只想排除一个嵌套文件夹，
    结果整棵子树都从检索面消失。
    """
    from utils.setting_schema import _DEFAULT_SKIP_DIRS
    from utils.setting_schema import get_unskip_dirs, sandbox_dir_name
    skip = get_skip_dirs()
    cfg_skip = load_obsidian_config().get("skip_dirs") or []
    user_skip = sorted({str(s).strip() for s in cfg_skip if str(s).strip()})
    unskip = get_unskip_dirs()
    sandbox_name = sandbox_dir_name()

    vault = Path(vault_path) if vault_path else _get_vault_path()
    if vault is None or not vault.exists():
        # 未配置也要把**默认项**给出去：GUI 要区分"谁排除的"，
        # 否则用户看到 .obsidian 被排除会以为是自己设的
        return {"vault_path": None, "configured": False, "top_dirs": [],
                # state 三态（2026-11-05）：界面按它说“没启用 / 启用了但没配目录 / 正常”
                "state": "disabled" if vault is None else "unconfigured",
                "root_files": 0, "scanned": 0, "total": 0,
                "skip_dirs": sorted(skip), "user_skip_dirs": user_skip,
                "default_skip_dirs": sorted(set(_DEFAULT_SKIP_DIRS)),
                "unskip_dirs": unskip, "sandbox_dir": sandbox_name}

    counts, root_files, scanned, total = {}, 0, 0, 0
    for md in vault.rglob("*.md"):
        try:
            rel = md.relative_to(vault)
        except ValueError:
            continue
        parts = rel.parts
        total += 1
        top_excluded = bool(parts) and parts[0] in skip
        nested_skip = sorted({p for p in parts[1:] if p in skip})
        excluded = top_excluded or bool(nested_skip)
        if not excluded:
            scanned += 1
        if len(parts) == 1:
            root_files += 1
            continue
        top = parts[0]
        d = counts.setdefault(top, {"files": 0, "excluded": top_excluded,
                                    "partial": False, "nested_skip": set()})
        d["files"] += 1
        if top_excluded:
            d["excluded"] = True
        elif nested_skip:
            d["partial"] = True
            d["nested_skip"].update(nested_skip)

    top_dirs = [{"name": k, "files": v["files"], "excluded": v["excluded"],
                 "partial": (not v["excluded"]) and v["partial"],
                 "nested_skip": sorted(v["nested_skip"])}
                for k, v in sorted(counts.items(), key=lambda x: -x[1]["files"])]

    # C3（2026-11-20）：默认排除项里有些目录**不含 .md**（`.obsidian` / `.git`），
    # 只按 .md 统计的话它们根本不会出现在清单里 —— 用户想“显式放开”就找不到入口。
    # 这里把**盘上真实存在**的默认项补进清单（files=0，前端如实显示“无 .md”）。
    seen = {d["name"] for d in top_dirs}
    for name in sorted(set(_DEFAULT_SKIP_DIRS)):
        if name in seen:
            continue
        try:
            if (vault / name).is_dir():
                top_dirs.append({"name": name, "files": 0,
                                 "excluded": name in skip, "no_md": True,
                                 "partial": False, "nested_skip": []})
        except OSError:
            continue

    return {
        "vault_path": str(vault.resolve()), "configured": True,
        # 目录一个都没配 → 扫描面正常但“检索其实什么都不会注入”，界面要说得出来
        "state": "unconfigured" if vault_dirs_state() == "unconfigured" else "ok",
        "top_dirs": top_dirs, "root_files": root_files,
        "scanned": scanned, "total": total,
        "skip_dirs": sorted(skip),
        "user_skip_dirs": user_skip,
        # 随包默认项（不是用户配的）：GUI 要能区分"谁排除的"，否则用户看到
        # ".obsidian 被排除"会以为是自己设的
        "default_skip_dirs": sorted(set(_DEFAULT_SKIP_DIRS)),
        # C3（2026-11-20）：已显式放开的默认项 + 沙盒目录名（后者恒排除，界面禁用勾选）
        "unskip_dirs": unskip,
        "sandbox_dir": sandbox_name,
    }


# 路径**不进模块级缓存**（2026-10-31 修，与 skip_dirs 同一处坑）。
#
# 原实现是“首次调用即固化”：`_vault_path` 一旦被赋值，进程内就不再重读配置。
# 界面新加的“填库路径”保存后，`scan_vault()` 仍旧扫旧库，而且**一句提示都没有**
# —— 与 2026-10-31 修掉的 `_skip_dirs` 快照是同一个病（那次用户已经怀疑过
# “排除项是不是没生效”）。
#
# `setting_schema.load_obsidian_config()` 自带配置缓存，所以每次调用并不贵；
# 需要强制重读配置时仍走 `_reload_config()`（它只清缓存）。
def _get_vault_path():
    return get_vault_path()


def _get_sandbox_dir():
    return get_sandbox_dir()


def _reload_config():
    """清配置缓存（测试/配置变更后调用）。

    路径不再有本模块的快照，所以这里只需要清 `setting_schema` 的缓存。
    """
    reset_obsidian_config_cache()


# 跳过目录（非正典内容）——A1 配置化：常量已删，改由 utils.setting_schema
# 的 get_skip_dirs() 提供（默认通用四项：.obsidian/.git/.hermes/.agent_context）。
# 私人项（数字前缀模板目录、其他项目目录等）由用户在 system.local.yaml 的
# obsidian.skip_dirs 里追加——发布物零私人痕迹（拍板③）。
#
# ⚠️ 2026-10-31：这里**刻意不再缓存**（原来 `_skip_dirs = get_skip_dirs()` 在
# import 时求值一次）。那个模块级快照造成了“界面显示已排除、实际仍被检索”：
#   · `scan_vault_preview` 每次调 get_skip_dirs() → 用户一点保存，预览面立刻变小；
#   · `scan_vault`（设定集导入的真源）用模块级快照 → 进程不重启就一直是旧集合。
# 用户 2026-10-30 的原话是“不确定是否真的生效”—— 他的怀疑是对的，且**不是**配置写错。
# 判据：凡“用户改了配置要立刻生效”的读取点，都必须在**调用时**取值
# （与 utils/kb_index.py 同源同口径：那边一直是实时读，从未出过这个毛病）。

# frontmatter 键
NAME_KEYS = ["name", "title", "id"]
TAG_KEYS = ["tags", "tag", "aliases", "alias", "category", "categories"]
TYPE_KEYS = ["type", "kind", "category"]
DESC_KEYS = ["description", "summary", "desc", "简介", "描述"]
LOCKED_KEYS = ["locked", "lock", "immutable"]
RELATION_KEYS = ["relations", "relationships", "relation"]

# 停用词（与 kb_index.py 保持一致）
STOP_WORDS = set(
    "的 了 是 在 我 有 和 就 不 人 都 一 一个 上 也 到 说 要 去 你 会 着 没有 看 好 自己 这 他 她 它 们 那 些 什么 怎么 吗 吧 呢 啊 嗯 哈 呀 嘛 被 把 让 给 从 对 与 等 最 更 太 非常 已经 可以 可能 应该 必须 需要 进行 通过 使用 作为 属于 由于 因为 所以 但是 如果 则 而 且 或 但 却 并 且 以及 中 后 前 内 外 下 时 地 得 里 中 之间 方面 部分 类型 方法 系统 功能 信息 内容 结构 方式 过程 结果 作用 目的 意义 影响 问题 情况 工作 学习 研究 发展 应用 技术 设计 实现 支持 提供 包含 具有 采用 基于 结合 利用 建立 创建 完成 实现 形成 产生 发生 存在 包括 涉及 相关 主要 重要 基本 一定 一定 通常 一般 往往 容易 难以 不同 相同 相似 类似 对应 对应 相应"
    .split()
)


def _parse_frontmatter(text):
    """解析 YAML frontmatter，返回 (dict, body_start_offset)。"""
    m = re.match(r'^---\s*\n(.*?)\n---', text, re.S)
    if not m:
        return {}, 0
    fm_text = m.group(1)
    fm = {}
    for line in fm_text.splitlines():
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        kv = re.match(r'^(\w+)[：:]\s*(.+)', line)
        if kv:
            key = kv.group(1).strip()
            val = kv.group(2).strip().strip('"').strip("'")
            fm[key] = val
    return fm, m.end()


def _safe_list(v):
    """确保值为列表。"""
    if isinstance(v, list):
        return v
    if isinstance(v, str):
        return [v]
    return []


def normalize_term(term):
    """归一化词：小写、去首尾标点、去纯数字。"""
    t = term.strip().lower().rstrip("的了是在我")
    if len(t) < 2 or len(t) > 12:
        return None
    if t.isdigit():
        return None
    if t in STOP_WORDS:
        return None
    return t


def extract_terms(text):
    """从文本中提取有意义的词（中文 2-4 gram + 英文单词）。"""
    terms = set()
    # 英文单词
    for m in re.finditer(r'[a-zA-Z][a-zA-Z0-9_]+', text):
        t = normalize_term(m.group())
        if t and len(t) >= 2:
            terms.add(t)
    # 中文 n-gram (2-4)
    cn_chars = re.findall(r'[一-鿿]', text)
    s = ''.join(cn_chars)
    for n in (2, 3, 4):
        for i in range(len(s) - n + 1):
            term = s[i:i + n]
            if term not in STOP_WORDS and 2 <= len(term) <= 12:
                terms.add(term)
    return terms


#: 词条之间的双向链接（2026-11-11）。此前清洗正文时 `re.sub(r'[#*`\[\]]', '', body)`
#: 把 `[[阿禾的师父]]` 变成纯文字，**链接语义直接消失** —— 作者在 Obsidian 里写下的
#: 关联关系，系统一个字都没留。结果就是“模型不会举一反三”：不是不会，是没人告诉它
#: 这条词条和哪几条有关。这里先把关系抽出来存成 `links`，注入时才能做一跳扩散。
_WIKILINK_RE = re.compile(r"\[\[([^\]\|#]+)(?:[#\|][^\]]*)?\]\]")


def extract_wikilinks(text, limit=50):
    """从正文里抽 `[[目标]]` / `[[目标|别名]]` / `[[目标#小节]]` 的目标名（去重、保序）。"""
    out, seen = [], set()
    for m in _WIKILINK_RE.finditer(text or ""):
        name = m.group(1).strip()
        if not name or name in seen:
            continue
        seen.add(name)
        out.append(name)
        if len(out) >= limit:
            break
    return out


def scan_vault(vault_path=None, skip_dirs=None, tag_root=None, dirs=None):
    """扫描 Obsidian vault，建立结构化索引。

    多库（2026-11-07，B3 B 模型）时由 `scan_vault_multi()` 逐根调用本函数：

    - `skip_dirs`：本次扫描的排除目录（None = 用全局 `get_skip_dirs()`，
      即默认四项 + 当前库的本地追加项）；给值时以“默认四项 + 这批”为准 ——
      每个库自己的排除项存在 `vaults.json` 里，不该被当前库的配置带过去。
    - `tag_root`：给条目路径加前缀（非当前库用库名），避免两个库有同名相对路径
      时在 `inject_context` 的 dict key 上互相覆盖。当前库不加前缀
      （既有 canon/locked 比对依赖原样的相对路径）。
    - `dirs`：**这个库自己的**五类目录（2026-11-08，0.9.1 验收第 2 条）。
      不给（None）= 用当前库的全局映射（单库行为逐字不变）；给空 dict = 明确"这个库没配"，
      照实返回 `meta.dirs_configured=false`，由调用方去说"这个库扫不到东西是因为没配目录"。
      ⚠️ 旧实现所有库共用一套目录，两个库结构不同时辅库必然扫空 —— 而且**不报错**。

    返回 {
        "characters": [{name, path, tags, type, locked, relations, snippet}],
        "world": [{name, path, tags, type, snippet}],
        "timeline": [{name, path, tags, snippet}],
        "meta": {vault_path, built_at, character_count, world_count}
    }
    """
    vault = Path(vault_path) if vault_path else _get_vault_path()
    if vault is None:
        raise ValueError(
            "未配置 Obsidian vault 路径：请在 config/system.yaml 的 "
            "obsidian.vault_path 填写你的知识库目录（vault 本体只读；"
            "不用 Obsidian 联动可忽略本功能）。")
    characters = []
    world_entries = []
    timeline_entries = []

    # 排除集合**在调用时取**（不是 import 时的模块级快照）——
    # 用户在 GUI 勾掉一个目录后，下一次 scan_vault 就必须跟着变。
    # 见上方 `_skip_dirs` 变量处的说明（2026-10-31 修“界面已排除、实际仍收”）。
    if skip_dirs is None:
        skip = get_skip_dirs()
    else:
        from utils.setting_schema import _DEFAULT_SKIP_DIRS
        skip = set(_DEFAULT_SKIP_DIRS) | {str(s).strip() for s in skip_dirs if str(s).strip()}

    def _rel(md_file):
        """条目路径（多库时非当前库加库名前缀，见 docstring）。"""
        r = md_file.relative_to(vault).as_posix()
        return ("%s/%s" % (tag_root, r)) if tag_root else r

    # 角色目录。⚠️ 2026-09-21 修复**跨类目污染与重复**：
    # 原写法把**父目录**（设定根）也放进列表并配 `rglob`，于是它递归扫到了
    # 地点/概念等兄弟类目，把地点名、法规名这类条目也当成角色，
    # 且角色目录下的条目被扫两遍（各重复一次）—— 实测一个小 vault 就扫出重复角色，
    # 加上了若干本该归 world 的条目。这正是归档数据“characters 数组里大半不是人”
    # 的生产者侧根因。
    #
    # 现在**只认角色目录**（rglob，它有子类目）。这与 `utils.setting_schema.path_kind`
    # 的判据一致：`<设定根>\<角色目录>\<子类目>\<名>.md` 才是人物，
    # `<设定根>\<其他类目>\...` 不是。
    #
    # 刻意**不把设定根放进角色列表**：直接躺在设定根下的松散文件
    # （总纲/说明/索引页）绝大多数不是人物，归入 world 更合理（见下）。
    # 早先版本把父目录同时放进 char/world 两处，靠"角色优先"的排除规则决出归属，
    # 会把“散装说明”这类条目判成角色。
    from utils.setting_schema import normalize_vault_dirs as _nd
    vd = _nd(dirs) if dirs is not None else get_vault_dirs()
    _dirs_configured = any(str(v or "").strip() for v in vd.values())
    if not _dirs_configured:
        # 三态里的 unconfigured：vault 路径填了、五类目录都没填。
        # 只提示一次，且明确说“不是故障、在哪配”—— 旧版每类各刷一条，
        # 用户每天看到 3 条警告，以为软件坏了（试跑 P2-4）。
        _warn_once(
            "vault-unconfigured",
            "[obsidian_bridge] 知识库目录五类都没配 —— 本轮不注入 vault 词条（不是故障）。"
            "要接库：设置页“设定目录”点选，或 config/system.local.yaml 的 obsidian.vault_dirs。")

    def _sub(rel):
        """vault 下相对目录：`设定/人物` → vault/设定/人物（段数任意，按 `/` 或 `\` 拆）。

        **空串 = 未指定**（2026-11-03）：绝不能让空串回落成 vault 根 —— 那会把整个库
        当成"角色目录"扫一遍。这里给一个必然不存在的占位，交给调用方的 exists() 判。
        """
        seg = [s for s in str(rel).replace("\\", "/").split("/") if s]
        return Path(vault, *seg) if seg else Path(vault, "__未指定__")

    def _root_of(rel):
        """目录键的第一段（“设定/人物”→“设定”）：世界观散装兜底与角色根同源。"""
        seg = [s for s in str(rel).replace("\\", "/").split("/") if s]
        return seg[0] if seg else ""

    def _warn_missing(path, key, value):
        """A1 修法 2：零扫告警——目录落空不再静默 continue。

        2026-11-03：**未指定 ≠ 配错**。出厂不再预设目录，所以空值要说“这一类本轮不注入”
        而不是“目录不存在”（后者会让用户以为配置坏了）。
        2026-11-05（试跑 P2-4）：两者各自**只提示一次**；五类全没配时只出一条
        “都没配”的说明（见 scan_vault 顶部），不再每类刷一遍。
        """
        if not _dirs_configured:
            return                      # 全没配：顶部那条统一说明已经讲清楚了
        if not str(value or "").strip():
            _warn_once("vault-nodir:" + key,
                       f"[obsidian_bridge] {key} 目录未指定 —— 这一类本轮不注入（不是故障）。"
                       "可在设置页“设定目录”点选，或让 AI 用 /config/vault_probe 扫一遍给提案。")
            return
        _warn_once("vault-missing:" + key,
                   f"[obsidian_bridge] 目录不存在、跳过：{path}（vault_dirs.{key}={value!r}）"
                   "——若与你的 vault 结构不符，请在 config/system.local.yaml 的 "
                   "obsidian.vault_dirs 填真实目录（设置页“设定目录”也能点选）。")

    # 角色根 = vault_dirs.characters（默认“设定/人物”；用户真实结构走本地覆盖）。
    char_dirs = [
        (_sub(vd["characters"]), True),
    ]
    for char_dir, recursive in char_dirs:
        if not char_dir.exists():
            _warn_missing(char_dir, "characters", vd["characters"])
            continue
        for md_file in (char_dir.rglob("*.md") if recursive
                        else char_dir.glob("*.md")):
            if any(part in skip for part in md_file.relative_to(vault).parts):
                continue
            try:
                text = md_file.read_text(encoding='utf-8', errors='ignore')
            except Exception:
                continue
            fm, body_start = _parse_frontmatter(text)
            body = text[body_start:]
            # 空骨架页（模板占位 / 空文件）没有可注入的内容 —— 通用判据，
            # 不依赖任何目录名或文件名（旧版按“文件名含索引/模板”猜，
            # 实测会误杀 13 个真设定词条）
            if is_uninjectable(body):
                continue
            name = ""
            for k in NAME_KEYS:
                v = fm.get(k)
                if v:
                    name = v if isinstance(v, str) else str(v[0])
                    break
            if not name:
                name = md_file.stem
            tags = []
            for k in TAG_KEYS:
                v = fm.get(k)
                if v:
                    tags = _safe_list(v)
                    break
            type_ = ""
            for k in TYPE_KEYS:
                v = fm.get(k)
                if v:
                    type_ = v if isinstance(v, str) else str(v[0])
                    break
            locked = False
            for k in LOCKED_KEYS:
                v = fm.get(k)
                if v and str(v).lower() in ('true', 'yes', '1', '是'):
                    locked = True
                    break
            relations = []
            for k in RELATION_KEYS:
                v = fm.get(k)
                if v:
                    relations = _safe_list(v)
                    break
            desc = ""
            for k in DESC_KEYS:
                v = fm.get(k)
                if v:
                    desc = v if isinstance(v, str) else str(v[0])
                    break
            # 全文（2026-11-11）：`snippet` 只是索引用的摘要，写作时要的是**原文**。
            # 此前只存前 200~300 字且把换行压成空格，几十万字的词条实际只有开头进了
            # 提示词，后面全丢（作者原话：“有效信息 0 个字”）。这里把正文整段存进
            # `body`（保留换行/列表结构），注入时以它为准，snippet 继续当索引。
            plain = re.sub(r'[#*`\[\]]', '', body).strip()
            if not desc:
                desc = plain[:200].replace('\n', ' ').strip()
            rel_path = _rel(md_file)
            characters.append({
                "name": name,
                "path": rel_path,
                "tags": tags[:10],
                "type": type_,
                "locked": locked,
                "relations": relations[:20],
                "snippet": desc[:300],
                "body": plain,
                "links": extract_wikilinks(body),
                "source": "vault",
            })

    # 世界观目录。同样：类目 rglob，父目录仅 glob（见上面的污染说明）。
    # 设定根兜底 = characters 键的第一段（“设定/人物”→“设定”），与角色根同源。
    world_dirs = [
        (_sub(vd["locations"]), True),
        (_sub(vd["factions"]), True),
        (_sub(vd["concepts"]), True),
        (_sub(_root_of(vd["characters"])), False),   # 兜底：仅直接子文件
    ]
    for world_dir, recursive in world_dirs:
        if not world_dir.exists():
            continue  # 类目/兜底缺失不告警（根缺失时 characters 已告警过一次）
        for md_file in (world_dir.rglob("*.md") if recursive
                        else world_dir.glob("*.md")):
            if any(part in skip for part in md_file.relative_to(vault).parts):
                continue
            try:
                text = md_file.read_text(encoding='utf-8', errors='ignore')
            except Exception:
                continue
            fm, body_start = _parse_frontmatter(text)
            body = text[body_start:]
            # 空骨架页（模板占位 / 空文件）没有可注入的内容 —— 通用判据，
            # 不依赖任何目录名或文件名（旧版按“文件名含索引/模板”猜，
            # 实测会误杀 13 个真设定词条）
            if is_uninjectable(body):
                continue
            name = ""
            for k in NAME_KEYS:
                v = fm.get(k)
                if v:
                    name = v if isinstance(v, str) else str(v[0])
                    break
            if not name:
                name = md_file.stem
            tags = []
            for k in TAG_KEYS:
                v = fm.get(k)
                if v:
                    tags = _safe_list(v)
                    break
            type_ = ""
            for k in TYPE_KEYS:
                v = fm.get(k)
                if v:
                    type_ = v if isinstance(v, str) else str(v[0])
                    break
            plain = re.sub(r'[#*`\[\]]', '', body).strip()
            snippet = plain[:300].replace('\n', ' ').strip()
            rel_path = _rel(md_file)
            world_entries.append({
                "name": name,
                "path": rel_path,
                "tags": tags[:10],
                "type": type_,
                "snippet": snippet,
                "body": plain,          # 全文（2026-11-11）：摘要只作索引，注入用正文
                "links": extract_wikilinks(body),
                "source": "vault",
            })

    # 时间线目录 = vault_dirs.timeline（默认“年表”）
    timeline_dir = _sub(vd["timeline"])
    if not timeline_dir.exists():
        _warn_missing(timeline_dir, "timeline", vd["timeline"])
    if timeline_dir.exists():
        for md_file in timeline_dir.rglob("*.md"):
            if any(part in skip for part in md_file.relative_to(vault).parts):
                continue
            try:
                text = md_file.read_text(encoding='utf-8', errors='ignore')
            except Exception:
                continue
            fm, body_start = _parse_frontmatter(text)
            body = text[body_start:]
            # 空骨架页（模板占位 / 空文件）没有可注入的内容 —— 通用判据，
            # 不依赖任何目录名或文件名（旧版按“文件名含索引/模板”猜，
            # 实测会误杀 13 个真设定词条）
            if is_uninjectable(body):
                continue
            name = ""
            for k in NAME_KEYS:
                v = fm.get(k)
                if v:
                    name = v if isinstance(v, str) else str(v[0])
                    break
            if not name:
                name = md_file.stem
            tags = []
            for k in TAG_KEYS:
                v = fm.get(k)
                if v:
                    tags = _safe_list(v)
                    break
            plain = re.sub(r'[#*`\[\]]', '', body).strip()
            snippet = plain[:300].replace('\n', ' ').strip()
            rel_path = _rel(md_file)
            timeline_entries.append({
                "name": name,
                "path": rel_path,
                "tags": tags[:10],
                "snippet": snippet,
                "body": plain,          # 全文（2026-11-11）：同世界观条目
                "links": extract_wikilinks(body),
                "source": "vault",
            })

    # 去重 + 跨类目排除。
    # 去重键用 `path` 而非 `name`：同名异实体是合法的
    # （真实数据里“鲸民”是种族、“鲸民之城”是地点）。
    # 排除是为了防“同一个文件既算角色又算世界观”——父目录 glob 与类目 rglob
    # 理论上不相交，但配置变更/符号链接下可能重叠，这里显式兜住。
    _seen = set()
    _uniq_chars = []
    for c in characters:
        if c["path"] in _seen:
            continue
        _seen.add(c["path"])
        _uniq_chars.append(c)
    characters = _uniq_chars
    _char_paths = {c["path"] for c in characters}

    _seen = set()
    _uniq_world = []
    for w in world_entries:
        if w["path"] in _seen or w["path"] in _char_paths:
            continue
        _seen.add(w["path"])
        _uniq_world.append(w)
    world_entries = _uniq_world

    _seen = set()
    _uniq_tl = []
    for t in timeline_entries:
        if t["path"] in _seen:
            continue
        _seen.add(t["path"])
        _uniq_tl.append(t)
    timeline_entries = _uniq_tl

    # A1 修法 2：零扫汇总告警。vault 已启用却三类全空 ≈ vault_dirs 与真实
    # 结构不匹配（旧版此时静默返回全空、下游注入恒空——F4 的近亲）。
    # 2026-11-05：只有**配了目录**才说这句。五类全没配是 unconfigured（正常），
    # 那句“扫描结果全空”只会让人以为坏了。
    state = "unconfigured"
    if _dirs_configured:
        if not (characters or world_entries or timeline_entries):
            state = "mismatch"
            _warn_once("vault-empty",
                       "[obsidian_bridge] 配了 vault 目录但一条都扫不出来 —— 大概率是 "
                       "obsidian.vault_dirs 与你的真实结构不匹配。每人 Obsidian 布局不同："
                       "请在 config/system.local.yaml 的 obsidian.vault_dirs 里填你的"
                       "真实目录（角色/地点/势力/概念/年表五键），无需改代码。")
        else:
            state = "ok"

    return {
        "characters": characters,
        "world": world_entries,
        "timeline": timeline_entries,
        "meta": {
            "vault_path": str(vault.resolve()),
            "built_at": datetime.now().isoformat(),
            "state": state,
            "dirs_configured": _dirs_configured,
            "character_count": len(characters),
            "world_count": len(world_entries),
            "timeline_count": len(timeline_entries),
        },
    }


# ---------------------------------------------------------------- 多库同时读（B3 B 模型，2026-11-07）
#
# ## 为什么改（作者原话）
#
# “多库同时生效 B（多库一起读），用户本来就可能不止一个库。”
# 此前只有 A 模型：书签能登记多个库，但同一时刻只有 `vault_path` 那一个参与扫描。
#
# ## 口径（先定死，别“看情况”）
#
# 1. **优先级 = 当前库第一，然后按书签顺序**：同名条目（同一个角色/地点/概念
#    来自两个库）由靠前的库赢，被覆盖的那条记进 `meta.conflicts` 并在界面点名。
# 2. **每个库用自己的排除项**（`vaults.json` 的 `skip_dirs`），不把当前库的
#    本地排除项带到别的库上；默认四项（.obsidian 等）所有库共用。
# 3. **默认只关不掉当前库**：`enabled` 缺省为 true（作者要的就是“一起读”），
#    但当前库永远参与扫描 —— 否则写作输入会突然变成空。
# 4. **门控**：`obsidian.vault_model = multi` 才多根扫描；`single` = 回到旧行为。
#    缺省为 multi（2026-11-07 作者拍板）。
VAULTS_STATE_REL = "data/state/vaults.json"
VAULT_MODELS = ("single", "multi")


def get_vault_model():
    """当前扫描模型：single（一次一个）/ multi（同时读，默认）。"""
    raw = str(load_obsidian_config().get("vault_model") or "").strip().lower()
    return raw if raw in VAULT_MODELS else "multi"


def _norm_path(p):
    return str(p or "").replace("\\", "/").rstrip("/").lower()


def get_vault_roots():
    """本次扫描要读的所有根（按优先级）。返回 [{path,name,primary,skip_dirs,enabled}]。

    单库模型 / 只有当前库时返回一个元素 —— 与改动前逐字等价。
    坏掉的 `vaults.json` 不抛：书签丢了只是少读一个库，不该让写作失败。
    """
    primary = _get_vault_path()
    if primary is None:
        return []
    from utils.setting_schema import normalize_vault_dirs as _nd0
    roots = [{"path": str(primary), "name": primary.name, "primary": True,
              "skip_dirs": None, "enabled": True, "dirs": _nd0(get_vault_dirs()),
              "dirs_source": "local"}]
    if get_vault_model() != "multi":
        return roots
    # ⚠️ 书签文件必须跟着**项目根**走，不能跟 CWD 走。
    # 2026-11-08 实测：`nf_api.py --root <别的项目>` 时，本函数按 CWD 读到了
    # 仓库自己的 vaults.json —— 界面显示“乙库已启用”但 active_count=0，两边对不上。
    # 与 `_read_yaml_config` 同一条纪律：显式 ROOT 优先，CWD 兜底。
    try:
        from utils import config_io as _cio
        _base = getattr(_cio, "ROOT", None)
    except Exception:                                          # noqa: BLE001
        _base = None
    fp = (Path(_base) / VAULTS_STATE_REL) if _base else Path(VAULTS_STATE_REL)
    if not fp.is_file():
        return roots
    try:
        doc = json.loads(fp.read_text(encoding="utf-8"))
    except Exception:                                          # noqa: BLE001
        return roots
    seen = {_norm_path(primary)}
    for it in (doc.get("items") or []):
        if not isinstance(it, dict) or not it.get("path"):
            continue
        p = str(it["path"])
        key = _norm_path(p)
        if key in seen:
            continue
        if not it.get("enabled", True):
            continue
        # 目录不在了就跳过 —— 但要让调用方看得见（meta.dead_roots），不能静默少读
        if not Path(p).is_dir():
            roots.append({"path": p, "name": it.get("name") or Path(p).name,
                          "primary": False, "skip_dirs": [], "enabled": True,
                          "dirs": _nd0(it.get("dirs")), "dirs_source": "bookmark",
                          "missing": True})
            continue
        seen.add(key)
        _own = _nd0(it.get("dirs"))
        _has_own = any(v for v in _own.values())
        roots.append({"path": p, "name": it.get("name") or Path(p).name,
                      "primary": False, "skip_dirs": list(it.get("skip_dirs") or []),
                      # 2026-11-08（0.9.1 验收第 2 条）：**每个库可以有自己的五类目录**。
                      # 没单独配 → 沿用当前库那一套（老用户两个库结构相同，不能突然扫空）；
                      # 沿用时 source=inherited，界面据此提示“结构不同就单独配”。
                      "dirs": _own if _has_own else _nd0(get_vault_dirs()),
                      "dirs_source": "bookmark" if _has_own else "inherited",
                      "enabled": True})
    return roots


def scan_vault_multi():
    """多根扫描 + 同名条目去重（当前库优先）。

    合并结果与 `scan_vault()` 同形（characters / world / timeline / meta），
    多出来的 meta 字段：`vault_model`、`vaults`（每库篇数）、`conflicts`（被覆盖的条目）、
    `dead_roots`（书签里目录已不在的库）。调用方不需要改渲染逻辑。
    """
    roots = get_vault_roots()
    if not roots:
        return scan_vault()          # 未配置：沿用原有报错（说清在哪配）
    merged = {"characters": [], "world": [], "timeline": []}
    conflicts, dead, per = [], [], []
    unconfigured = []                 # 没配五类目录的库（扫了也等于没扫）
    suspect = []                      # 沿用当前库目录却一条没扫到（多半结构不同）
    seen_names = {}                  # 归一名 -> 先出现的库名
    for r in roots:
        if r.get("missing"):
            dead.append({"path": r["path"], "name": r["name"]})
            per.append({"path": r["path"], "name": r["name"], "primary": False,
                        "state": "missing", "characters": 0, "world": 0, "timeline": 0})
            continue
        try:
            data = scan_vault(r["path"], skip_dirs=r.get("skip_dirs"),
                              tag_root=(None if r["primary"] else r["name"]),
                              # 2026-11-08（0.9.1 验收第 2 条）：**这个库自己的**五类目录。
                              # 不传的话所有库共用当前库那一套，结构不同的库必然扫空且不报错。
                              dirs=r.get("dirs"))
        except Exception:                                      # noqa: BLE001
            dead.append({"path": r["path"], "name": r["name"], "error": "扫描失败"})
            continue
        _d = (data.get("meta") or {}).get("dirs_configured")
        per.append({"path": r["path"], "name": r["name"], "primary": bool(r["primary"]),
                    "state": (data.get("meta") or {}).get("state"),
                    # 这个库配了目录没有（界面要能说"它扫不到是因为没配"，
                    # 而不是让作者以为多库坏了 —— 0.9.1 验收第 2 条）。
                    "dirs_configured": bool(_d),
                    "dirs_source": r.get("dirs_source") or ("local" if r["primary"] else "bookmark"),
                    "dirs": r.get("dirs") or {},
                    "characters": len(data["characters"]),
                    "world": len(data["world"]),
                    "timeline": len(data["timeline"])})
        if not _d:
            unconfigured.append({"path": r["path"], "name": r["name"]})
        elif (r.get("dirs_source") == "inherited"
              and not (data["characters"] or data["world"] or data["timeline"])):
            # 沿用了当前库的目录，却一条都没扫到 → 多半是这个库结构不同。
            # 不判失败（可能真的是空库），但要点名，否则又回到"扫空且不报错"。
            suspect.append({"path": r["path"], "name": r["name"]})
        for kind in ("characters", "world", "timeline"):
            for e in data[kind]:
                nm = normalize_term(e.get("name") or "")
                if nm and nm in seen_names:
                    conflicts.append({"name": e.get("name"), "kind": kind,
                                      "kept": seen_names[nm], "dropped": r["name"]})
                    continue
                if nm:
                    seen_names[nm] = r["name"]
                e2 = dict(e)
                e2["vault"] = r["name"]
                e2["vault_path"] = r["path"]
                merged[kind].append(e2)
    primary_root = roots[0]
    merged["meta"] = {
        "vault_path": primary_root["path"],
        "built_at": datetime.now().isoformat(),
        "vault_model": get_vault_model(),
        "vaults": per,
        "conflicts": conflicts,
        "dead_roots": dead,
        "unconfigured_vaults": unconfigured,
        "suspect_inherited_vaults": suspect,
        "state": "ok",
        "dirs_configured": any(str(v or "").strip() for v in get_vault_dirs().values()),
        "character_count": len(merged["characters"]),
        "world_count": len(merged["world"]),
        "timeline_count": len(merged["timeline"]),
    }
    return merged


def inject_context(query, vault_data=None, top_k=5, max_chars=500):
    """为写作阶段注入相关词条上下文。

    返回格式化的上下文字符串，可直接注入提示词模板。
    """
    if vault_data is None:
        # 多库同时读（2026-11-08）：写作输入与扫描面必须同源，
        # 否则“界面说读了两个库、实际只注入了当前库”。
        vault_data = scan_vault_multi()

    query_terms = extract_terms(query)
    if not query_terms:
        return ""

    # 计分：IDF 加权 + 条目名精确匹配加分
    scores = {}  # path -> score
    for term in query_terms:
        for char in vault_data["characters"]:
            name_term = normalize_term(char.get("name", ""))
            if name_term and term == name_term:
                scores[char["path"]] = scores.get(char["path"], 0) + 5
            # 标签匹配
            for tag in char.get("tags", []):
                tag_term = normalize_term(tag)
                if tag_term and term == tag_term:
                    scores[char["path"]] = scores.get(char["path"], 0) + 2
        for entry in vault_data["world"]:
            name_term = normalize_term(entry.get("name", ""))
            if name_term and term == name_term:
                scores[entry["path"]] = scores.get(entry["path"], 0) + 5
            for tag in entry.get("tags", []):
                tag_term = normalize_term(tag)
                if tag_term and term == tag_term:
                    scores[entry["path"]] = scores.get(entry["path"], 0) + 2

    # 排序取 top
    ranked = sorted(scores.items(), key=lambda x: -x[1])[:top_k]
    if not ranked:
        return ""

    parts = []
    for path, score in ranked:
        # 查找条目
        entry = None
        for char in vault_data["characters"]:
            if char["path"] == path:
                entry = char
                break
        if not entry:
            for w in vault_data["world"]:
                if w["path"] == path:
                    entry = w
                    break
        if not entry:
            continue
        tag_str = f"（相关度：{score}）"
        parts.append(f"### {entry['name']}{tag_str}\n{entry['snippet']}\n")

    return "\n".join(parts)


# ---------------------------------------------------------------- locked 违例（2026-10-01）

def _iter_setting_entries(setting):
    """设定集 → [(来源区块, 条目)]。只取顶层“list of dict”区块。

    刻意**不递归**：设定集是 `{"characters": [...], "world": [...],
    "timeline": [...]}` 这样的结构，locked 条目就躺在这些列表里。
    递归下去只会把角色条目内部的 relations 当作独立条目。
    """
    out = []
    if not isinstance(setting, dict):
        return out
    for key, val in setting.items():
        if not isinstance(val, list):
            continue
        for it in val:
            if isinstance(it, dict):
                out.append((str(key), it))
    return out


def _norm_path(p):
    """路径归一（只用于“是不是同一条目”的判定，不用于写盘）。"""
    return str(p or "").replace("/", "\\").strip().strip("\\").lower()


def _match_setting_entry(entries, path=None, name=None):
    """在设定集条目里找匹配项。优先级：vault `path` → `name` → 别名根名。

    抽成函数是为了让 `check_locked_violations` 与 `sync_diff` 用**同一份**匹配判据
    —— 本仓吃过“判据复制 N 份 = 同一 bug 修两遍只修一处”的亏（见 MEMORY）。
    返回 `(来源区块, 条目, 命中方式)` 或 `None`。
    """
    lpath = _norm_path(path)
    lname = str(name or "").strip()
    lroot = base_name(lname)
    if lpath:
        for where, e in entries:
            if _norm_path(e.get("path")) == lpath:
                return (where, e, "path")
    if lname:
        for where, e in entries:
            if str(e.get("name") or "").strip() == lname:
                return (where, e, "name")
    if lroot:
        for where, e in entries:
            if base_name(str(e.get("name") or "")) == lroot:
                return (where, e, "alias")
    return None


def check_locked_violations(vault_data=None, setting_path=None):
    """确定性检查：vault 里 `locked=true` 的条目是否在最终设定集中被删除 / 丢锁定 / 改名。

    ## 诚实边界：只能做“结构性违逆”

    “locked 不可违逆”的**完整**语义是"不许与它冲突"（语义级）——机器判不了
    "本章事实是否与 locked 设定矛盾"，硬做只会产出噪音。但违逆有几种
    **结构性**表现是确定可判的，本函数只做这几种：

    | type | 判据 | 真实危害 |
    |---|---|---|
    | `missing` | locked 条目在设定集里**找不到**（依次按 vault path / name / 别名根名匹配） | stage1 归并把硬约束条目弄丢 |
    | `lock_lost` | 条目还在，但 `locked` 标志**不为真** | 角色卡不再打印“⚠ 不可违逆”→ **静默降级** |
    | `renamed` | 设定集里同 vault path 的条目**换了名字** | 改名绕过硬约束 |

    ## ⚠️ 空结果 ≠ 通过

    两种情况本检查**不生效**，此时明确回报 `checked=False` + `reason`：
    ① vault 里一个 `locked=true` 都没有；② 最终设定集尚未生成。
    这是刻意的 —— 一个永远说"没问题"的检查器比没有检查器更危险
    （本模块此前就吃过这个亏：`locked_violations` 曾经恒为空列表）。

    返回 dict：{violations, locked_total, matched, checked, reason, setting_path}
    """
    result = {"violations": [], "locked_total": 0, "matched": 0,
              "checked": False, "reason": "", "setting_path": ""}

    if vault_data is None:
        # locked 是“写作必须遵守”的硬约束：任何一个启用库里的 locked 条目都算数。
        vault_data = scan_vault_multi()

    locked = [c for c in (vault_data or {}).get("characters", []) if c.get("locked")]
    result["locked_total"] = len(locked)
    if not locked:
        result["reason"] = ("vault 中没有任何 locked=true 条目 → 本检查未生效"
                            "（空结果 ≠ 无违例）")
        return result

    path = Path(setting_path) if setting_path else Path("data/setting/setting.json")
    result["setting_path"] = str(path)
    if not path.exists():
        result["reason"] = ("最终设定集不存在（" + str(path) + "）→ 无从比较"
                            "（空结果 ≠ 无违例）")
        return result
    try:
        setting = json.loads(read_text(path))
    except Exception as e:                                    # noqa: BLE001
        result["reason"] = "设定集解析失败：" + repr(e)
        return result

    entries = _iter_setting_entries(setting)
    for lc in locked:
        lname = str(lc.get("name") or "").strip()
        lpath = str(lc.get("path") or "").strip()

        # 匹配优先级：path（最稳，但只有 vault 路径写出的条目才有）→ name → 别名根名
        # （判据提取在 _match_setting_entry，与 sync_diff 共用同一份）
        hit = _match_setting_entry(entries, lpath, lname)

        if hit is None:
            result["violations"].append({
                "type": "missing", "name": lname, "path": lpath,
                "detail": ("locked 条目“" + (lname or lpath) + "”在最终设定集中"
                           "找不到 —— 硬约束已丢失"),
            })
            continue

        where, entry, how = hit
        result["matched"] += 1
        ename = str(entry.get("name") or "").strip()

        if (how == "path" and lname and ename
                and ename != lname and base_name(ename) != base_name(lname)):
            result["violations"].append({
                "type": "renamed", "name": lname, "to": ename, "where": where,
                "detail": ("locked 条目“" + lname + "”被改名为“" + ename +
                           "”（同一 vault 路径，名字被换）"),
            })
            continue

        if not is_locked(entry):
            result["violations"].append({
                "type": "lock_lost", "name": lname, "where": where,
                "detail": ("设定集条目“" + (ename or lname) + "”的 locked 标志丢失"
                           " —— 写作注入时不再提示“不可违逆”"),
            })

    result["checked"] = True
    return result


def _keyset(entries, get_path, get_name):
    """条目列表 → (path 集, name 集, 别名根名集)，用于“存在性”并集判定。"""
    paths, names, roots = set(), set(), set()
    for e in entries:
        p = _norm_path(get_path(e))
        if p:
            paths.add(p)
        n = str(get_name(e) or "").strip()
        if n:
            names.add(n)
            r = base_name(n)
            if r:
                roots.add(r)
    return paths, names, roots


def sync_diff(vault_data=None, setting_path=None):
    """vault ↔ 设定集 **内容级对账**（A4 同步 diff 闸门；确定性、零 token）。

    一条命令报全四类差异，而不是让用户东跑一个命令西跑一个：

    | 类别 | 判据 | 危害 / 处置 |
    |---|---|---|
    | `missing` | vault 有、设定集没有 | canon 被 stage1 归并吞掉 → 必须处理 |
    | `added` | 设定集有、vault 没有 | stage1 新造的实体 → 人工确认后回写 vault |
    | `renamed` | 同一 vault 路径，名字被换 | 改名绕过 locked 硬约束 |
    | `lock_lost` | 条目还在，但 `locked` 标志丢了 | 角色卡不再打印“⚠ 不可违逆”→ **静默降级** |

    `renamed` / `lock_lost` 直接复用 `check_locked_violations`（那份判据只做
    “结构性违逆”—— 语义冲突机器判不了，硬做只会变噪音），**不另写一份匹配逻辑**。

    ## ⚠️ 空结果 ≠ 一致

    vault 未配置 / 无角色条目 / 设定集未生成 → `checked=False` + `reason`，
    明确回报"没查"。绝不让“0 个差异”被读成"对得上"。

    `missing`/`added` 的存在性判定用“path ∨ name ∨ 别名根名”的**并集**
    （宽松，宁少报不多报），与 locked 检查“三者全不匹配才算 missing”等价。

    返回 dict：{checked, reason, vault_total, setting_total, setting_path,
                 missing, added, renamed, lock_lost, locked}
    """
    result = {
        "checked": False, "reason": "",
        "vault_total": 0, "setting_total": 0, "setting_path": "",
        "missing": [], "added": [], "renamed": [], "lock_lost": [],
    }
    if vault_data is None:
        # ⚠️ 这里**刻意只扫当前库**：sync_diff 比的是“库里的条目 vs 已导入的设定集”，
        # 而“导入设定集”是单库整体替换语义（A 模型）。把辅库条目混进来，会把
        # “这个库还没导入过”报成一堆假缺失。写作/审核那几处才用 scan_vault_multi。
        vault_data = scan_vault()
    vchars = list((vault_data or {}).get("characters", []))
    result["vault_total"] = len(vchars)
    if not vchars:
        result["reason"] = ("vault 未配置或没有任何角色条目 → 无从对账"
                            "（空结果 ≠ 一致）")
        return result

    path = Path(setting_path) if setting_path else Path("data/setting/setting.json")
    result["setting_path"] = str(path)
    if not path.exists():
        result["reason"] = ("最终设定集不存在（" + str(path) + "）→ 无从对账"
                            "（空结果 ≠ 一致）")
        return result
    try:
        setting = json.loads(read_text(path))
    except Exception as e:                                    # noqa: BLE001
        result["reason"] = "设定集解析失败：" + repr(e)
        return result

    entries = _iter_setting_entries(setting)
    result["setting_total"] = len(entries)

    s_paths, s_names, s_roots = _keyset([e for _, e in entries],
                                        lambda e: e.get("path"),
                                        lambda e: e.get("name"))
    v_paths, v_names, v_roots = _keyset(vchars,
                                        lambda c: c.get("path"),
                                        lambda c: c.get("name"))

    def _present(p, n, paths, names, roots):
        p = _norm_path(p)
        n = str(n or "").strip()
        r = base_name(n)
        return bool((p and p in paths) or (n and n in names) or (r and r in roots))

    # vault → 设定集：canon 条目丢了
    for c in vchars:
        if _present(c.get("path"), c.get("name"), s_paths, s_names, s_roots):
            continue
        result["missing"].append({
            "name": str(c.get("name") or "").strip(),
            "path": str(c.get("path") or "").strip()})

    # 设定集 → vault：新增实体（只算被判为“角色”的条目，避免世界观条目刷屏）
    for where, e in entries:
        if not is_character(e):
            continue
        if _present(e.get("path"), e.get("name"), v_paths, v_names, v_roots):
            continue
        result["added"].append({
            "name": str(e.get("name") or "").strip(), "where": where,
            "path": str(e.get("path") or "").strip()})

    lock = check_locked_violations(vault_data, setting_path)
    for v in lock["violations"]:
        if v["type"] == "renamed":
            result["renamed"].append(v)
        elif v["type"] == "lock_lost":
            result["lock_lost"].append(v)
    result["locked"] = lock

    result["checked"] = True
    return result


def check_consistency(text, vault_data=None):
    """检查写作产物是否偏离正典。

    返回 {
        "conflicts": [...],            # ⚠ 恒为空，见下
        "warnings": [...],             # 疑似新角色（启发式，召回有限）
        "locked_violations": [...],    # ✅ 已实现（仅结构性违逆，见 check_locked_violations）
        "locked_report": {...},        # locked 检查的元信息（是否生效 / 为何未生效）
        "implemented": [...],          # 本次**真正执行**的检查项
        "unimplemented": [...],        # **未实现**的检查项（空结果 ≠ 无问题）
        "caveat": str,                 # 使用前必读的说明
    }

    ## ⚠️ 2026-09-21 诚实化（此前是“假安心”）

    本函数此前**恒返回全零**，而调用方/CLI 会打印“冲突：0 个 / 警告：0 个 /
    locked 违例：0 个”—— 看起来像“一致性检查通过”，实际是**什么都没查**。
    这正是本项目最忌讳的假成功：一个永远说"没问题"的检查器比没有检查器更危险，
    因为它制造虚假信心。

    实测（2026-09-21）：输入“苏芷与观澜在砾城对峙，观澜质问封锁法令。”
    （其中“观澜”是 vault 中不存在的角色、且提到了 locked 的“苏芷”），
    三个计数**全是 0**。

    两个具体原因：
    1. `conflicts` / `locked_violations` 是**硬编码的空列表**，代码里从未 append。
       “locked 不可违逆”目前只是**提示级**约束（`build_character_card` 会在
       角色卡里写一行“⚠ locked 条目，绝对不可违逆”），**没有任何验证器**。
       要做成检查级需要语义判断（正典事实 vs 本章事实），属设计决策，未实现。
    2. `warnings` 用 `re.findall(r'[一-鿿]{2,4}', text)` —— 对连续汉字串做**贪心
       切片**，切出的 4 字块与人名边界完全对不上。“苏芷与观澜在砾城对峙”被切成
       “苏芷与观”/“潮神在砾城”/“对峙”，**“观澜”根本不会作为一个候选出现**。
       中文未登录人名识别需要分词器（jieba 之类），本项目未引入该依赖。

    因此现在**显式声明**实现范围，让调用方无法把空结果误读为"通过"。

    ## ✅ 2026-10-01：`locked_violations` 落地（只做结构性判据）

    `locked` 检查接上了，但**只覆盖结构性违逆**：条目在最终设定集中
    缺失 / 丢了 locked 标记 / 被改名（判据见 `check_locked_violations`）。
    语义级冲突（"本章事实是否与 locked 设定矛盾"）**依旧不碰** ——
    机器判不准，硬做只会把噪音塞进报告。

    元信息放在返回值的 `locked_report` 里：`checked=False` 表示本次检查
    **没有生效**（vault 无 locked 条目，或设定集尚未生成）。调用方必须
    据此区分“查过且没问题”与“根本没查”。
    """
    if vault_data is None:
        # 审稿一致性对照的也是“写作时实际读到的那些库”。
        vault_data = scan_vault_multi()

    conflicts = []
    warnings = []
    # locked 检查（确定性）。⚠️ 不吞异常：拿不到结论时必须显式说明“没查”，
    # 而不是静默返回空列表 —— 后者正是本函数此前被诟病的那种假安心。
    try:
        locked_report = check_locked_violations(vault_data=vault_data)
    except Exception as e:                                    # noqa: BLE001
        locked_report = {"violations": [], "locked_total": 0, "matched": 0,
                         "checked": False, "reason": "locked 检查异常：" + repr(e),
                         "setting_path": ""}
    locked_violations = locked_report["violations"]

    existing_names = {c["name"] for c in vault_data["characters"]}
    existing_aliases = set()
    for c in vault_data["characters"]:
        for alias in c.get("tags", []):
            if alias:
                existing_aliases.add(alias)

    from collections import Counter
    # 改用**滑动窗口**（每个位置取 2/3/4 字）收集候选，替代原来的贪心切片。
    # 这能显著提高召回（“观澜”在“苏芷与观澜在”里能被窗口覆盖到），
    # 但代价是候选里混入大量跨词边界的噪声 —— 靠下面的 known-name 剔除 +
    # 停用词 + 频次阈值压制。**这不是分词，召回与精确率都是启发式的。**
    cn_runs = re.findall(r'[一-鿿]+', text)
    candidates = []
    for run in cn_runs:
        for n in (2, 3, 4):
            for i in range(len(run) - n + 1):
                candidates.append(run[i:i + n])
    counter = Counter(candidates)

    # 与已知角色名/别名有重叠的候选一律剔除（避免把“苏芷与”“汐与暮”当成新角色）
    known = {n for n in (existing_names | existing_aliases) if n}

    def _overlaps_known(cand):
        return any(k and (k in cand or cand in k) for k in known)

    # 常见非角色词（原表保留；跨词边界的噪声主要靠频次阈值过滤）
    common_words = {
        "角色", "设定", "世界观", "剧情", "情节", "故事", "小说", "章节",
        "大纲", "素材", "写作", "创作", "作者", "读者", "作品", "文本",
        "描述", "介绍", "说明", "注释", "参考", "引用", "来源", "出处",
        "推测", "猜测", "假设", "可能", "应该", "必须", "需要", "可以",
        "不行", "不能", "不会", "不要", "不是", "没有", "无法",
        "解释", "表达", "表示", "显示", "展示", "呈现",
        "之际", "之时", "之间", "之后", "之前", "的话", "一个", "什么",
        "怎么", "这个", "那个", "他们", "她们", "自己", "已经", "而是",
        "但是", "可是", "然而", "不过", "虽然", "尽管", "因为", "所以",
        "如果", "那么", "而且", "并且", "或者", "还是", "要么", "既然",
        "于是", "突然", "忽然", "然后", "接着", "随后", "最后", "终于",
        "开始", "结束", "发现", "质问", "对峙", "封锁", "法令",
    }

    for name, count in counter.most_common(60):
        if count < 3:                      # 滑动窗口噪声大 → 阈值比原来(2)更严
            continue
        if name in known or name in STOP_WORDS or name in common_words:
            continue
        if _overlaps_known(name):
            continue
        warnings.append({
            "type": "new_character_suspect",
            "entry_name": name,
            "detail": (f"文本中出现 {count} 次，但 vault 中无匹配角色名"
                       f"（启发式候选，可能是跨词边界噪声，需人工确认）"),
        })

    caveat = ("空结果**不代表**写作产物与正典一致：conflicts 尚未实现；"
              "locked_violations 只覆盖结构性违逆（缺失 / 丢锁定 / 改名），"
              "不覆盖语义冲突；warnings 仅为启发式候选。")
    if not locked_report.get("checked"):
        caveat += (" ⚠️ 本次 locked 检查**未生效**：" +
                   str(locked_report.get("reason") or "原因未知") +
                   " —— 此时的空结果更不能当成“通过”。")
    return {
        "conflicts": conflicts,
        "warnings": warnings,
        "locked_violations": locked_violations,
        "locked_report": locked_report,
        "implemented": ["new_character_suspect（疑似新角色，启发式）",
                        "locked_violations（locked 条目 缺失/丢锁定/改名，确定性）"],
        "unimplemented": ["conflicts（正典事实冲突 —— 需语义判断，机器判不准）"],
        "caveat": caveat,
    }


def _validate_sandbox_path(filename, subdir=""):
    """校验最终路径在沙盒内，防止路径遍历。

    返回 (ok, error_message)。
    """
    cfg = _load_obsidian_config()
    path_traversal_guard = cfg.get("path_traversal_guard", True)

    if path_traversal_guard:
        # 拒绝绝对路径
        if filename.startswith("/") or filename.startswith("\\") or (len(filename) > 1 and filename[1] == ":"):
            return False, f"拒绝绝对路径: {filename}"

        # 构建最终路径
        sandbox = _get_sandbox_dir()
        if subdir:
            sandbox = sandbox / subdir
        out = sandbox / filename

        # 解析后检查是否在沙盒内
        try:
            out_resolved = out.resolve()
            sandbox_resolved = sandbox.resolve()
            if not out_resolved.is_relative_to(sandbox_resolved):
                return False, f"路径遍历风险: {filename} 不在沙盒内"
        except Exception as e:
            return False, f"路径解析失败: {e}"

    return True, ""


def write_sandbox(filename, content, subdir="", kind="", source=""):
    """写入沙盒（只读原稿，只写沙盒），并登记为**待审**产物。

    Args:
        filename: 文件名
        content: 文件内容
        subdir: 子目录（如 "角色"、"世界观"）
        kind: 产物类型（如 "outline_proposal"），供审核队列分类
        source: 产物来源（如 "outline_refine v3"），供审核时判断上下文

    Returns:
        (ok, message)

    ⚠️ 2026-09-21：写入后自动在 `data/state/sandbox_manifest.json` 登记为
    `pending`（待审）。此前沙盒只是“往目录丢文件”，用户无法区分新稿与已确认稿，
    也没有“驳回”这个动作。
    """
    ok, err = _validate_sandbox_path(filename, subdir)
    if not ok:
        return False, err

    sandbox = _get_sandbox_dir()
    if subdir:
        sandbox = sandbox / subdir
    sandbox.mkdir(parents=True, exist_ok=True)

    out = sandbox / filename
    write_text(out, content)

    # 登记审核状态（登记失败不影响写入 —— 但要说明，否则成审核盲区）
    try:
        from utils import sandbox_review as srv
        rel = str(out.relative_to(sandbox)).replace("\\", "/")
        entry, changed = srv.register(rel, sandbox, kind=kind, source=source)
        tag = "待审" if changed else "内容未变，保留原审核状态"
        print(f"[sandbox] 已登记审核状态: {rel}（{tag}）")
    except Exception as e:                         # noqa: BLE001
        print(f"[sandbox] ⚠ 审核状态登记失败（该产物会在审核队列里缺失）: {e}")
    return True, f"已写入沙盒: {out}"


def push_to_sandbox(source_path, subdir="", kind="", source=""):
    """推送产物到沙盒（只读原稿，只写沙盒），并登记为**待审**。

    Args:
        source_path: 源文件路径
        subdir: 子目录
        kind / source: 供审核队列分类（见 `write_sandbox`）

    Returns:
        (ok, message)
    """
    src = Path(source_path)
    if not src.exists():
        return False, f"源文件不存在: {src}"

    ok, err = _validate_sandbox_path(src.name, subdir)
    if not ok:
        return False, err

    sandbox = _get_sandbox_dir()
    if subdir:
        sandbox = sandbox / subdir
    sandbox.mkdir(parents=True, exist_ok=True)

    out = sandbox / src.name
    content = read_text(src)
    write_text(out, content)

    try:
        from utils import sandbox_review as srv
        rel = str(out.relative_to(sandbox)).replace("\\", "/")
        entry, changed = srv.register(rel, sandbox, kind=kind, source=source)
        print(f"[sandbox] 已登记审核状态: {rel}（{'待审' if changed else '内容未变，保留原状态'}）")
    except Exception as e:                         # noqa: BLE001
        print(f"[sandbox] ⚠ 审核状态登记失败（该产物会在审核队列里缺失）: {e}")
    return True, f"已推送到沙盒: {out}"


def list_sandbox(subdir=""):
    """列出沙盒内容。"""
    sandbox = _get_sandbox_dir()
    if subdir:
        sandbox = sandbox / subdir
    if not sandbox.exists():
        return []
    return [str(p.relative_to(sandbox)) for p in sandbox.rglob("*") if p.is_file()]


def export_sandbox(output_dir, subdir=""):
    """导出沙盒内容为 Obsidian 可导入格式。

    Args:
        output_dir: 输出目录
        subdir: 子目录

    Returns:
        (ok, message)
    """
    sandbox = _get_sandbox_dir()
    if subdir:
        sandbox = sandbox / subdir
    if not sandbox.exists():
        return False, "沙盒为空"

    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    count = 0
    for md_file in sandbox.rglob("*.md"):
        content = read_text(md_file)
        out = out_dir / md_file.name
        write_text(out, content)
        count += 1

    return True, f"已导出 {count} 个文件到 {out_dir}"


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Obsidian 知识库联动桥")
    sub = parser.add_subparsers(dest="cmd")

    p_scan = sub.add_parser("scan", help="扫描 Obsidian vault")
    p_scan.add_argument("--vault", default=None, help="vault 路径（覆盖配置）")
    p_scan.add_argument("--output", default="data/state/obsidian_index.json", help="输出路径")

    p_inject = sub.add_parser("inject", help="注入上下文")
    p_inject.add_argument("query", help="查询文本")
    p_inject.add_argument("--top", type=int, default=5, help="返回数量")

    p_check = sub.add_parser("check", help="检查一致性")
    p_check.add_argument("file", help="待检查文件")

    p_locked = sub.add_parser(
        "locked", help="检查 locked 条目是否被违逆（确定性，零 token）")
    p_locked.add_argument("--setting", default=None,
                          help="设定集路径（默认 data/setting/setting.json）")

    p_diff = sub.add_parser(
        "diff", help="vault 与设定集内容级对账（缺失/新增/改名/丢 locked，零 token）")
    p_diff.add_argument("--setting", default=None,
                        help="设定集路径（默认 data/setting/setting.json）")
    p_diff.add_argument("--json", action="store_true", help="输出 JSON")

    p_push = sub.add_parser("push", help="推送到沙盒")
    p_push.add_argument("file", help="源文件路径")
    p_push.add_argument("--subdir", default="", help="子目录")

    p_list = sub.add_parser("list", help="列出沙盒内容")
    p_list.add_argument("--subdir", default="", help="子目录")

    p_config = sub.add_parser("config", help="显示当前配置")

    args = parser.parse_args()

    if args.cmd == "scan":
        data = scan_vault(args.vault)
        write_text(args.output, json.dumps(data, ensure_ascii=False, indent=2))
        print(f"扫描完成：{data['meta']['character_count']} 角色 + {data['meta']['world_count']} 世界观 + {data['meta']['timeline_count']} 时间线")
        print(f"输出：{args.output}")

    elif args.cmd == "inject":
        ctx = inject_context(args.query, top_k=args.top)
        print(ctx if ctx else "（无相关词条）")

    elif args.cmd == "check":
        text = read_text(args.file)
        result = check_consistency(text)
        # ⚠️ 输出必须让“什么没查”比“查了什么”更醒目 ——
        # 否则“0 个”会被读成“通过”，而实际是未实现。
        print("已实现的检查：")
        for c in result.get("implemented", []):
            print(f"  ✓ {c}")
        print("未实现的检查（空结果 ≠ 无问题）：")
        for u in result.get("unimplemented", []):
            print(f"  ✗ {u}")
        print("")
        print(f"疑似新角色候选：{len(result['warnings'])} 个（启发式，需人工确认）")
        for w in result["warnings"][:20]:
            print(f"  [{w['type']}] {w['entry_name']}: {w['detail']}")
        print(f"正典事实冲突：{len(result['conflicts'])} 个（**该检查未实现**）")
        lr = result.get("locked_report") or {}
        if lr.get("checked"):
            print(f"locked 违例：{len(result['locked_violations'])} 个"
                  f"（vault 内 locked 条目 {lr.get('locked_total', 0)} 个，"
                  f"匹配到 {lr.get('matched', 0)} 个）")
            for v in result["locked_violations"]:
                print(f"  [{v['type']}] {v['detail']}")
        else:
            print(f"locked 违例：**本次未生效** —— {lr.get('reason', '原因未知')}")
        print("")
        print(f"注意：{result.get('caveat', '')}")

    elif args.cmd == "locked":
        try:
            rep = check_locked_violations(setting_path=args.setting)
        except Exception as e:                                # noqa: BLE001
            print(f"无法执行 locked 检查：{e}")
            print("（vault 未配置时不启用联动；请在 config/system.yaml 的 "
                  "obsidian.vault_path 填你的知识库目录）")
            raise SystemExit(1)
        print("===== locked 条目检查（确定性）=====")
        print(f"vault 内 locked 条目：{rep['locked_total']} 个")
        print(f"设定集：{rep['setting_path']}")
        if not rep["checked"]:
            print(f"⚠️ 本次检查**未生效**：{rep['reason']}")
            raise SystemExit(1)
        print(f"匹配到：{rep['matched']} 个 / 违例：{len(rep['violations'])} 个")
        for v in rep["violations"]:
            print(f"  [{v['type']}] {v['detail']}")
        if not rep["violations"]:
            print("  （无结构性违例）")
            print("  注意：语义级冲突（正文是否与 locked 设定矛盾）**不在本检查范围**，"
                  "机器判不准。")
        raise SystemExit(1 if rep["violations"] else 0)

    elif args.cmd == "diff":
        try:
            rep = sync_diff(setting_path=args.setting)
        except Exception as e:                                # noqa: BLE001
            print(f"无法执行对账：{e}")
            print("（vault 未配置时不启用联动；请在 config/system.yaml 的 "
                  "obsidian.vault_path 填你的知识库目录）")
            raise SystemExit(1)
        if args.json:
            print(json.dumps(rep, ensure_ascii=False, indent=2))
            raise SystemExit(0 if rep["checked"] else 1)
        print("===== vault ↔ 设定集 内容级对账（确定性，零 token）=====")
        if not rep["checked"]:
            print(f"⚠️ 本次对账**未生效**：{rep['reason']}")
            raise SystemExit(1)
        print(f"vault 角色 {rep['vault_total']} 个 · 设定集条目 {rep['setting_total']} 个"
              f" · 设定集：{rep['setting_path']}")
        print(f"缺失（vault 有、设定集没有）：{len(rep['missing'])} 个")
        for m in rep["missing"][:30]:
            print(f"  - {m['name']}  {m['path']}")
        print(f"新增（设定集有、vault 没有，需人工确认是否回写）：{len(rep['added'])} 个")
        for a in rep["added"][:30]:
            print(f"  + {a['name']}  [{a['where']}]")
        print(f"改名：{len(rep['renamed'])} 个")
        for r in rep["renamed"]:
            print(f"  [{r['type']}] {r['detail']}")
        print(f"丢 locked：{len(rep['lock_lost'])} 个")
        for l in rep["lock_lost"]:
            print(f"  [{l['type']}] {l['detail']}")
        if not (rep["missing"] or rep["added"] or rep["renamed"] or rep["lock_lost"]):
            print("  （无差异）")
            print("  注意：语义级冲突（正文是否与 locked 设定矛盾）**不在本检查范围**。")
        raise SystemExit(1 if (rep["missing"] or rep["renamed"] or rep["lock_lost"]) else 0)

    elif args.cmd == "push":
        ok, msg = push_to_sandbox(args.file, args.subdir)
        print(msg)

    elif args.cmd == "list":
        files = list_sandbox(args.subdir)
        for f in files:
            print(f"  {f}")

    elif args.cmd == "config":
        print(f"vault_path: {_get_vault_path()}")
        print(f"sandbox_dir: {_get_sandbox_dir()}")

    else:
        parser.print_help()
