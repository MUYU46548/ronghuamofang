# -*- coding: utf-8 -*-
"""配置类 YAML 的**唯一**读取/定向写入入口（带重复键检测）。

## 为什么要有这个模块（2026-10-03）

PyYAML 对**重复键静默取后值** —— 不报错、不告警。本项目已经在这上面栽过两次：

1. `project.yaml` 的 `user_outline` 写了两遍 → 真实大纲被空值覆盖（2026-09-28，
   已由 `utils.project_config._UniqueKeyLoader` 修掉，但**只修了那一个文件**）；
2. `system.yaml` 的 `gates.agent_mode` 同时写了 true 与 false → 生效的是后者，
   而界面/代码看着"设过了"（2026-09-23，`nfctl check` 的重复键检测就是为此加的
   —— 但**检测**不等于**拒绝**，loader 照样静默覆盖）。

2026-10-03 又把止烧阈值（`budget.token_limit.*`）放进了 `system.yaml`：
配置被静默覆盖 = **熔断闸门形同虚设**。所以这里把判据收成一份，
并让所有配置读取走它（`tests/unit/test_config_strict_loader.py` 钉住"不许再有裸
`safe_load` 读 config"）。

## 分工（刻意切干净）

- **本模块**：管“字节 ↔ 结构”——读（严格）、写（定向改写，保留注释）、备份、回读校验。
- **`cost_tracker`**：管**语义**——token 阈值的默认预设、归一化、合法性校验。
  两边都不重复对方那份判据。
"""
import shutil
from datetime import datetime
from pathlib import Path

import yaml

from utils.file_io import read_text, write_text

ROOT = Path(__file__).resolve().parents[2]

SYSTEM_YAML = "config/system.yaml"
LOCAL_YAML = "config/system.local.yaml"
PROJECT_YAML = "config/project.yaml"
BACKUP_DIR = "config/history"


class ConfigError(ValueError):
    """配置文件有重复键 / 格式错误 / 写入后回读不一致。

    刻意继承 ValueError：调用方老代码里 `except Exception` / `except ValueError`
    都能接住，且能被 CLI 层收敛成"一行可行动的话"而不是 traceback。
    """


class _UniqueKeyLoader(yaml.SafeLoader):
    """重复键 → 抛错（PyYAML 默认静默取后值）。"""


def _construct_mapping(loader, node, deep=False):
    loader.flatten_mapping(node)
    mapping = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if key in mapping:
            raise ConfigError(
                "YAML 重复键 '%s'（第 %d 行）：PyYAML 默认会静默取后一个值，"
                "本项目显式拒绝 —— 否则“看着设过了、实际生效的是另一行”"
                "这类坑无法被发现。请删掉多余那一行；"
                "体检：python scripts/nfctl.py check" % (key, key_node.start_mark.line + 1))
        mapping[key] = loader.construct_object(value_node, deep=deep)
    return mapping


_UniqueKeyLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_mapping)


def load_config_yaml(path, default=None):
    """严格读取一个配置 YAML。

    - 文件不存在：返回 default（缺省 None）—— “未初始化”是合法状态，不该抛。
    - 重复键 / 语法错误：抛 `ConfigError`（带行号与修法）。
    - **相对路径 = CWD 项目优先，缺失才回退脚本仓根**（与
      `agent_guard.load_project_config` 同一判据，2026-10-05 统一）。
      为什么不是“固定解到仓根”：数据侧（progress.json / data/ 产物）全是 **CWD 相对**
      = 正在操作的那个项目；配置若固定读脚本仓根，就是“按 B 项目的配置写 A 项目的数据”。
      2026-10-04 A0 把相对路径一律解到仓根，本为修非仓库根 CWD 的 FileNotFoundError，
      却顺带架空了所有依赖 chdir 的调用方（审稿重试 / 自动重写两组测试同源挂掉即此）。
    """
    p = Path(path)
    if not p.is_absolute():
        cwd_p = Path.cwd() / p
        p = cwd_p if cwd_p.exists() else (ROOT / p)
    if not p.exists():
        if isinstance(default, Exception):
            raise default
        return default
    text = read_text(p)
    try:
        data = yaml.load(text, Loader=_UniqueKeyLoader)
    except ConfigError:
        raise
    except yaml.YAMLError as e:
        raise ConfigError("解析 %s 失败：%s　（请检查缩进/冒号；"
                          "体检：python scripts/nfctl.py check）"
                          % (p, str(e).replace("\n", " ")[:200])) from e
    return data


def load_config_text(text, default=None, strict=True):
    """从**一段文本**解析配置 YAML（不读文件）。

    与 `load_config_yaml` 同一份判据，只是入口从路径换成文本 —— 需要它的场景是
    “手里已经有文本、还要再解析一次”（例如写前算 diff、写后回读校验），
    那些地方再去 `yaml.safe_load` 就等于把“重复键静默覆盖”这条老坑重新挖开。

    - `strict=True`（默认）：重复键 / 语法错 → 抛 `ConfigError`（带行号）。
    - `strict=False`：任何异常 → 返回 `default`。**只在“能降级”的地方用**：
      例如 `_parse_flat` 要在写盘前对**用户可能已经写坏的**文件拍平键名，
      解析失败就当作“没有键”继续走 —— 它的结果从不被当成“配置是好的”。
      别拿这个档去读要参与运行的配置。
    """
    try:
        data = yaml.load(text or "", Loader=_UniqueKeyLoader)
    except ConfigError:
        if strict:
            raise
        return default
    except yaml.YAMLError as e:
        if strict:
            raise ConfigError("解析 YAML 失败：%s　（请检查缩进/冒号；"
                              "体检：python scripts/nfctl.py check）"
                              % str(e).replace("\n", " ")[:200]) from e
        return default
    return data if data is not None else (default if default is not None else {})


def deep_merge(base, override):
    """深度合并两个 dict，override 优先（列表整体替换，不做元素级拼接）。"""

    result = dict(base or {})
    for k, v in (override or {}).items():
        if k in result and isinstance(result[k], dict) and isinstance(v, dict):
            result[k] = deep_merge(result[k], v)
        else:
            result[k] = v
    return result


def as_flag(value, default=True):
    """把配置里的开关读成 bool —— 认 YAML 1.1 的 `off`/`on`。

    ## 为什么必须有这一层（2026-11-04 实测）

    YAML 1.1 把裸写的 `off` / `no` / `on` / `yes` 解析成**布尔**，
    于是 `str(cfg["gates"]["stage5_diff"]).lower() != "off"` 这种写法
    在用户写 `stage5_diff: off` 时得到 `"false"`，判据永远是"开" ——
    配置里写着关，程序照着开跑，且没有任何提示。

    认这几种写法：bool / "off,false,no,0,disabled,none" / 空串 → False；
    "on,true,yes,1,enabled" → True；其余（如 `block` / `warn` 这类档位词）
    返回 `default`（调用方本来就按"非关即开"处理）。
    """
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    s = str(value).strip().lower()
    if s in ("off", "false", "no", "0", "disabled", "none", ""):
        return False
    if s in ("on", "true", "yes", "1", "enabled"):
        return True
    return default


def load_pipeline_config(system_path=SYSTEM_YAML, local_path=LOCAL_YAML,
                         project_path=PROJECT_YAML):
    """流水线的标准配置入口。返回 (cfg, proj)。

    cfg = system.yaml ← system.local.yaml（深合并，local 优先）；
    proj = project.yaml。三者全部走严格 loader。
    """
    cfg = load_config_yaml(system_path) or {}
    local = load_config_yaml(local_path) or {}
    if local:
        cfg = deep_merge(cfg, local)
    proj = load_config_yaml(project_path) or {}
    return cfg, proj


# ---------------------------------------------------------------------------
# 定向写入（保留注释与排版）——给“设置”页用
#
# 为什么不定向 dump：`yaml.safe_dump` 会把注释、空行、键顺序全丢掉，
# 而 system.yaml 里大量注释是**使用说明**（阈值为什么这么设、哪个键在什么引擎下无效）。
# 与 `utils/project_config.set_book_fields` 同一套做法：按行替换 + 备份 + 写后回读校验。
# ---------------------------------------------------------------------------

def _indent_of(line):
    return len(line) - len(line.lstrip())


def _block_range(lines, idx, indent):
    """以 lines[idx]（缩进 indent）为块首，返回块体范围 [lo, hi)。

    ⚠️ 两件事都必须做对（2026-10-18 实测各踩了一次）：

    1. **必须容忍同缩进的序列项**：YAML 块序列里 `- 2000` 与所属键
       `target_words:` 同缩进（不是更深一层）。只按“缩进 <= indent 即块结束”判，
       块序列会被判成空块 → 替换首行后旧的 `- 2000` 残留成孤儿，
       整份 YAML 解析失败。
    2. **块尾的注释行不算块体**：范围用于 `_apply_one` 的 `del`，把块尾
       （下一个同级键之前）的注释也算进去，就会连同**下一个键的说明注释**一起删掉。
       实测：一次写 5 个键时 245 → 225 行，20 行说明文字被吞。
       所以 hi 必须停在**最后一个非注释行之后**。
    """
    last_content = idx          # 最后一个属于本块的内容行（不含注释/空行）
    hi = len(lines)
    for i in range(idx + 1, len(lines)):
        ln = lines[i]
        if not ln.strip() or ln.lstrip().startswith("#"):
            continue
        ind = _indent_of(ln)
        if ind <= indent and not ln.lstrip().startswith("- "):
            hi = i
            break
        if ind < indent:                       # 缩进更浅 → 一定不属于本块
            hi = i
            break
        last_content = i
    # 块尾回退：只保留到最后一个内容行，注释不进 del 范围
    return idx + 1, min(hi, last_content + 1)


def _find_key(lines, key, lo, hi, indent):
    """在 [lo, hi) 内找**恰好缩进为 indent** 的 `key:` 行，返回行号或 -1。"""
    for i in range(lo, hi):
        s = lines[i].strip()
        if not s or s.startswith("#"):
            continue
        if _indent_of(lines[i]) == indent and s.startswith(key + ":"):
            return i
    return -1


def _render_scalar(value):
    """把一个标量渲染成**YAML 正确**的一行（布尔用 true/false，字符串该引号就引号）。

    为什么不用 `str(value)`：`str(False)` = "False"，而 YAML 里合法写法是 `false`
    —— 写进去能被解析，但回读比对会不一致（会把一次成功写入误报成失败）。
    同理 `"true"`（字符串）必须写成 `'true'`，否则读回来变成布尔值（**静默改类型**）。

    多行值（块标量）不在本 API 范围内：直接拒绝，避免写出一行装不下的东西。
    """
    dumped = yaml.safe_dump(value, default_flow_style=True, allow_unicode=True)
    # PyYAML 给**裸标量**会附一个文档结束标记 `...`（引号标量则不会）→ 去掉它，
    # 只留一行真正的值。多行（块标量）不在本 API 范围内：直接拒绝。
    parts = [ln for ln in dumped.split("\n") if ln.strip() and ln.strip() != "..."]
    if len(parts) != 1:
        raise ConfigError("只支持单行标量值（多行请手工编辑配置）：%r" % (value,))
    return parts[0]


def _apply_one(lines, section_path, key, value, comment=None, allow_insert=True):
    """在内存里的 lines 上改写 `section_path.key`。返回 (ok, msg)。"""
    lo, hi, indent = 0, len(lines), -1
    missing_from = None
    for level in section_path:
        want = indent + 2 if indent >= 0 else 0
        idx = _find_key(lines, level, lo, hi, want)
        if idx < 0:
            missing_from = (level, lo, hi, want)
            break
        indent = want
        lo, hi = _block_range(lines, idx, indent)

    rendered = _render_scalar(value)

    if missing_from is not None:
        if not allow_insert:
            return False, "配置里没有 %s（且不允许插入）" % ".".join(section_path)
        level_key, ins_lo, ins_hi, ins_indent = missing_from
        pos = ins_hi
        # 回退跳过块尾的空行，插在块体最后一行之后（保持排版紧凑）
        while pos > ins_lo and not lines[pos - 1].strip():
            pos -= 1
        cur_indent = ins_indent
        new_lines = [" " * ins_indent + level_key + ":"]
        for deeper in section_path[section_path.index(level_key) + 1:]:
            cur_indent += 2
            new_lines.append(" " * cur_indent + deeper + ":")
        cur_indent += 2
        line = " " * cur_indent + key + ": " + rendered
        if comment:
            line += "  # " + str(comment).replace("\n", " ")
        new_lines.append(line)
        lines[pos:pos] = new_lines
        return True, rendered

    # 顶层键（`section_path` 为空）：缩进是 0，不是 `indent+2`。
    # 2026-10-31 实测教训：这里原本恒用 `indent + 2`，而空 section_path 时
    # indent = -1 → 写出 " engine: direct"（**前导 1 空格**），整份 YAML 从此
    # 解析失败（expected '<document start>'）。当时靠"写后回读校验"拦住并留了备份，
    # 但缺陷在渲染，不在校验 —— 校验只是最后一道网，不该经常接住自己人。
    want_indent = indent + 2 if indent >= 0 else 0
    idx = _find_key(lines, key, lo, hi, want_indent)
    line = " " * want_indent + key + ": " + rendered
    if comment:
        line += "  # " + str(comment).replace("\n", " ")
    if idx >= 0:
        # 替换既有键时，**连同旧值的续行一起删掉**。
        #
        # 为什么（2026-10-18 实测抓出）：把块序列
        #     target_words:
        #     - 2000
        #     - 5500
        # 改写成流式 `target_words: [5000, 9000]` 时，若只替换首行，旧的
        # `- 2000` / `- 5500` 会残留成孤儿序列 → **整份 YAML 解析失败**。
        # 写后回读能拦住（fail-closed），但文件此时已被写坏，只能靠备份回退
        # —— 缺陷在本函数，不在回读校验。
        _blo, _bhi = _block_range(lines, idx, indent + 2)
        del lines[_blo:_bhi]
        lines[idx] = line
    else:
        pos = hi
        while pos > lo and not lines[pos - 1].strip():
            pos -= 1
        lines[pos:pos] = [line]
    return True, rendered


def set_section_scalars(section_path, values, path=SYSTEM_YAML, comments=None,
                        allow_insert=True):
    """**一次写多个键**：一次备份、一次落盘、一次回读校验。

    为什么要批量：设置页保存 4 个阈值时若逐个调用单键版，会落 4 份备份、
    写 4 次盘，中途失败还会留下"改了一半"的配置。判据（定位/渲染/回读）与单键版**共用**
    （`set_section_scalar` 就是它的薄包装），不重复实现。

    返回 (ok, msg)。
    """
    if isinstance(section_path, str):
        section_path = (section_path,)
    comments = comments or {}
    p = Path(path)
    if not p.exists():
        return False, "配置文件不存在: " + str(p)
    lines = read_text(p).split("\n")
    rendered = {}
    for key, value in values.items():
        ok, res = _apply_one(lines, section_path, key, value,
                             comment=comments.get(key), allow_insert=allow_insert)
        if not ok:
            return False, res
        rendered[key] = res

    backup = None
    try:
        # 备份目录**跟着配置文件走**，不跟 CWD：`--root`/测试里写临时项目时，
        # CWD 相对路径会把备份落到别的项目里（真事故：迁移脚本备份到了运行目录）。
        bdir = p.parent / "history"
        bdir.mkdir(parents=True, exist_ok=True)
        backup = bdir / ("%s_%s.yaml" % (p.stem, datetime.now().strftime("%Y%m%d_%H%M%S")))
        shutil.copy2(p, backup)
    except OSError:
        backup = None

    write_text(p, "\n".join(lines))
    # 写后回读校验：严格 loader + **每个值都真落地且类型一致**（写坏就报错 + 指出备份）
    try:
        back = load_config_yaml(p) or {}
        node = back
        for level in section_path:
            node = (node or {}).get(level) or {}
    except Exception as e:                                  # noqa: BLE001
        return False, ("写入后回读失败（文件可能已写坏，备份在 %s）：%s"
                       % (backup, str(e)[:160]))
    bad = {k: (v, node.get(k)) for k, v in values.items() if node.get(k) != v}
    if bad:
        return False, ("写入后回读不一致（期望/实际：%s；备份在 %s）"
                       % ("；".join("%s %r≠%r" % (k, a, b) for k, (a, b) in bad.items()),
                          backup))
    return True, "已更新 %s：%s%s" % (
        ".".join(section_path),
        "、".join("%s=%s" % (k, rendered[k]) for k in values),
        ("（备份 %s）" % backup.name) if backup else "")


def set_section_scalar(section_path, key, value, path=SYSTEM_YAML,
                       comment=None, allow_insert=True):
    """把 `section_path.key` 定向改写为 value（保留注释与其它内容）。

    `section_path` 可以是字符串（顶层段）或元组（嵌套段，如 `("budget", "token_limit")`）——
    配置里绝大多数设置住在嵌套段下，只支持顶层段等于没法用。

    - 已存在该键 → 整行替换（旧的尾注释一并替换，避免留下与实际值矛盾的说明）。
    - 段/键不存在且 allow_insert → 按层级缩进补建（`budget:` → `  token_limit:` → `    key: v`）。
    - 写前备份到 config/history/，写后**用严格 loader 回读校验**（按值比较，不按字符串比）。

    返回 (ok: bool, msg: str)。实现是 `set_section_scalars` 的薄包装（判据只有一份）。
    """
    return set_section_scalars(section_path, {key: value}, path=path,
                               comments={key: comment} if comment else None,
                               allow_insert=allow_insert)
