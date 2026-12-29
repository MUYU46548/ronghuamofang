# -*- coding: utf-8 -*-
"""config/project.yaml 的定向读写（保留注释）。

支持的字段：
  book.style_notes —— 用户手写的风格笔记
  book.word_template —— Word 模板路径
  materials.scraps_dir —— 碎片目录
"""
import re
import shutil
from datetime import datetime
from pathlib import Path

from utils.file_io import read_text, write_text
from utils.config_io import load_config_yaml

ROOT = Path(__file__).resolve().parents[2]
PROJECT_YAML = ROOT / "config" / "project.yaml"
BACKUP_DIR = ROOT / "config" / "history"
#: 出厂保底模板（唯一来源）：book.word_template 未配置时用它，避免落到无模板硬编码。
#: GUI 的“恢复默认”与 stage7 / /export/word 都引用这个常量，不要再写第二份。
DEFAULT_WORD_TEMPLATE = "templates/出厂预设模板.docx"

_BOOK_RE = re.compile(r"^book\s*:")

# 注：原先这里自带一份 _UniqueKeyLoader（2026-09-28 为修 user_outline 重复键而写）。
# 2026-10-03 收敛到 utils/config_io（同一判据只留一份）—— 那份实现当年只护住了
# project.yaml，system.yaml 一直裸 safe_load 到本轮才修。

def load_project_yaml(path=None):
    """读 project.yaml（**严格**：重复键 → ConfigError，带行号与修法）。

    判据只有一份：委托给 `utils/config_io.load_config_yaml`（2026-10-03 收敛）。
    本模块原先自带一份 `_UniqueKeyLoader` 实现 —— 同一判据写两遍，
    迟早一处改了另一处没改（本轮正是"只修了 project.yaml、system.yaml 漏着"）。

    语义保持：文件不存在时抛 FileNotFoundError（老调用方依赖这个行为）。
    """
    p = Path(path) if path else PROJECT_YAML
    return load_config_yaml(p, default=FileNotFoundError("找不到配置文件: %s" % p))


def _indent_of(line):
    return len(line) - len(line.lstrip())


def _render_value(notes, indent):
    pad = " " * (indent + 2)
    body = (notes or "").replace("\r\n", "\n").replace("\r", "\n").strip("\n")
    if not body.strip():
        return ['""']
    lines = [ln.rstrip() for ln in body.split("\n")]
    while lines and not lines[-1].strip():
        lines.pop()
    if len(lines) == 1:
        quoted = lines[0].replace("\\", "\\\\").replace('"', '\\"')
        return ['"' + quoted + '"']
    # |-（strip）而不是 |：块字面量会把末尾换行也读进值里，
    # 导致“写入 A\nB → 回读 A\nB\n”不一致（2026-09-15 自检抓到）
    return ["|-"] + [(pad + ln if ln.strip() else "") for ln in lines]


def _find_book_block(lines):
    start = -1
    for i, ln in enumerate(lines):
        if _BOOK_RE.match(ln):
            start = i
            break
    if start < 0:
        return -1, -1
    end = start + 1
    indent = _indent_of(lines[start])
    while end < len(lines):
        line = lines[end]
        if line.strip() and not line.startswith(" " * (indent + 1)) and not line.startswith("\t"):
            break
        end += 1
    return start, end


def set_style_notes(notes):
    """写入 book.style_notes。

    2026-09-15 重写：原实现复用 _render_value 时对**多行**笔记逐行加缩进，会写出
    `  |`（丢掉 `style_notes:` 键名）+ 更深的续行 → project.yaml 直接解析失败
    （整条管线都会读不出配置）。现在统一走 set_book_fields 的块标量渲染与回读校验。
    """
    return set_book_fields({"style_notes": notes})


def get_project_config():
    """读取 project.yaml（带重复键检测）。

    2026-09-28: 原用 yaml.safe_load 静默取后值，导致 user_outline 重复键时
    真实大纲被空值覆盖。改用 _UniqueKeyLoader 显式拒绝重复键。
    """
    return load_project_yaml()


def get_style_notes():
    """读取 book.style_notes（缺失/为空/结构异常一律返回空串）。

    2026-09-15 修：nf_api 的 GET /config/style_notes 一直在 import 这个函数，
    但它从未存在过 → 控制台一打开“设置”页签就弹
    `ImportError: cannot import name 'get_style_notes' from 'utils.project_config'`。
    """
    try:
        cfg = get_project_config() or {}
    except Exception:
        return ""
    book = cfg.get("book")
    if not isinstance(book, dict):
        return ""
    notes = book.get("style_notes")
    if notes is None:
        return ""
    return notes if isinstance(notes, str) else str(notes)


# book: 块里可由 GUI 定向改写的标量字段（含注释保留）
BOOK_FIELDS = ("name", "genre", "chapters", "target_words", "style", "author",
               "language", "user_outline", "style_notes", "style_reference",
               "word_template", "form", "watermark_text")


def _book_key_re(key):
    return re.compile(r"^(\s*)" + re.escape(key) + r"\s*:(.*)$")


def _render_scalar(value, indent):
    """渲染单个 YAML 标量：整数不加引号（加了会被读回成字符串），字符串走 _render_value。"""
    if isinstance(value, bool):
        return ["true" if value else "false"]
    if isinstance(value, int):
        return [str(value)]
    return _render_value(str(value), indent)


def _eat_old_value(lines, i, end, indent, block_scalar):
    """跳过被替换键的旧值续行，返回新的下标。

    规则（保守，宁可少吃不误吃）：
      · 块标量（值以 | / > 开头）的续行可以是任意更深缩进的非空行
      · 普通值的续行只可能是更深缩进的**非注释**非空行（缩进注释属于文档，不能吃）
      · 空行只在块标量内部算续行，块外的空行是段落分隔，必须保留
    """
    while i < end:
        ln = lines[i]
        if not ln.strip():
            if not block_scalar:
                break
            i += 1
            continue
        if ln.lstrip().startswith("#"):
            break
        if _indent_of(ln) > indent:
            i += 1
            continue
        break
    return i


def set_book_fields(fields, root=None, allow_placeholder=False):
    """定向改写 config/project.yaml 的 book 块字段（保留注释与其它内容）。

    fields: {字段名: 值}，None 表示不修改；值里的换行按 YAML 块标量（|）渲染。
    allow_placeholder: **只给“归档后把骨架重置成没起名状态”这条内部路径用**
        （`switch_book._archive_root_items` 写 `PLACEHOLDER_BOOK`）。
        用户界面（`/config/book_fields`、首启向导）永远是 False —— 名字叫占位符
        的书不是一个可用的项目（2026-12-07 事故）。
    返回 (ok: bool, msg: str)。写后回读校验（写坏就报错，不留半成品）。
    """
    unknown = [k for k in fields if k not in BOOK_FIELDS]
    if unknown:
        return False, "不支持的字段: " + "、".join(unknown)
    todo = {k: v for k, v in fields.items() if v is not None}
    if not todo:
        return False, "没有要修改的字段"
    if "name" in todo and not str(todo["name"]).strip():
        return False, "书名不能为空"
    if "name" in todo and not allow_placeholder:
        # 占位符不是书名（2026-12-07，作者实测“书名真叫 `示例书名（待填写）` 整个项目废掉”）：
        # 让这个名字落进 project.yaml 等于把工作区永久停在“还没起名”的状态上 ——
        # 归档/建书/预检三条路径都把它当“没有书”，用户会得到一堆互相矛盾的说法。
        # 空名当时就拒（上一行），所以这里**只拒占位词**；要清空书名走归档骨架那条路。
        try:
            from utils.preflight import is_placeholder_name
        except Exception:                                    # noqa: BLE001
            is_placeholder_name = lambda s: not str(s).strip()  # noqa: E731
        if is_placeholder_name(todo["name"]):
            return False, ("“%s”是占位符，不是书名 —— 换一个真名字（例如《雾港》）。"
                           "这个名字留给“还没起名”的工作区用，写进去之后归档/预检都会把它当成没有书。"
                           % str(todo["name"]).strip())
    if "chapters" in todo:
        try:
            n = int(todo["chapters"])
        except (TypeError, ValueError):
            return False, "章节数必须是整数"
        if not (1 <= n <= 999):
            return False, "章节数须在 1-999 之间"
        todo["chapters"] = n
    if "form" in todo:
        # 文体（2026-10-20）：取值只有 FORMS 里那几个。写错一个字母 → 整条流水线
        # 退回叙事口径（而用户以为选了散文），所以这里必须**拒写**，不能回落。
        from utils.writing_form import FORMS
        v = str(todo["form"]).strip()
        if v not in FORMS:
            return False, "不支持的文体: %s（可选：%s）" % (v, "、".join(FORMS))
        todo["form"] = v
    if "watermark_text" in todo:
        # 成品水印（2026-12-29）：页眉里的一行文字，空 = 关闭。
        # 只接受单行；换行/连续空白会压成一个空格，太长直接拒写（不放坏版面）。
        from utils.docx_watermark import MAX_CHARS, normalize_watermark_text
        wm = normalize_watermark_text(todo["watermark_text"])
        if len(wm) > MAX_CHARS:
            return False, ("水印文字最多 %d 个字（现在 %d 个）—— 水印是每页一行，"
                           "太长会缩到看不清" % (MAX_CHARS, len(wm)))
        todo["watermark_text"] = wm

    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    # 2026-12-06（实测事故）：不传 root 时落回 PROJECT_YAML（= 脚本所在项目根），
    # 在 --root / 单测场景下会**写进另一个项目的 project.yaml**（本轮把仓库根那份
    # 的书名改成了测试值）。调用方是 API/多工作区时必须传 root。
    target = Path(PROJECT_YAML)
    backup_dir = BACKUP_DIR
    if root:
        target = Path(root) / "config" / "project.yaml"
        backup_dir = Path(root) / "config" / "history"
    if not target.is_file():
        return False, "找不到 project.yaml：%s" % target
    backup_dir.mkdir(parents=True, exist_ok=True)
    src = read_text(target)
    shutil.copy2(target, backup_dir / f"project_{datetime.now().strftime('%Y%m%d_%H%M%S')}.yaml")
    lines = src.split("\n")
    start, end = _find_book_block(lines)

    applied, missed = [], []
    for key, value in todo.items():
        key_re = _book_key_re(key)
        if start >= 0:
            out, done = [], False
            i = start
            while i < end:
                m = key_re.match(lines[i])
                if m and not done:
                    indent = len(m.group(1))
                    old_val = m.group(2).strip()
                    block_scalar = old_val.startswith("|") or old_val.startswith(">")
                    rendered = _render_scalar(value, indent)
                    out.append(" " * indent + key + ": " + rendered[0])
                    out.extend(rendered[1:])
                    i = _eat_old_value(lines, i + 1, end, indent, block_scalar)
                    done = True
                    continue
                out.append(lines[i])
                i += 1
            if done:
                lines = lines[:start] + out + lines[end:]
                end = start + len(out)
                applied.append(key)
                continue
            # 块内没有这个键 → 插到块尾。
            # ⚠️ 缩进必须**跟随 book 块本身**，不能写死 4（2026-10-03 修，P2）：
            # 本项目 project.yaml 的 book 用 2 空格缩进，而这里原先写死
            # `pad = " " * 4` → 插出来的新键比同级键深一级 →
            # **整份 project.yaml 直接变成非法 YAML**（"mapping values are not allowed
            # here"）。实测路径：switch_book 归档后要把 project.yaml 重置成空白骨架
            # （`set_book_fields` 插入 author/user_outline/style_notes/style 四个**新键**）
            # → 写出的骨架文件解析不了 → 下次换书 `current_book_name()` 静默拿到空书名。
            # 原先它被 `except Exception: return ""` 吞掉，没人看见；把读取侧改成严格
            # loader（同一轮的 P2 修复）后，这条路径立刻显形 —— 正是"静默损坏"的标本。
            book_indent = _indent_of(lines[start]) if start >= 0 else 0
            key_indent = book_indent + 2
            pad = " " * key_indent
            rendered = _render_scalar(value, key_indent)
            new_lines = [pad + key + ": " + rendered[0]] + rendered[1:]
            lines = lines[:end] + new_lines + lines[end:]
            end += len(new_lines)
            applied.append(key)
        else:
            # 连 book: 块都没有 → 在文件末尾补一个
            rendered = _render_scalar(value, 0)
            lines = lines + ["", "book:", "  " + key + ": " + rendered[0]] + rendered[1:]
            applied.append(key)
            missed.append("book 块缺失，已在文件末尾补建")

    text = "\n".join(lines)
    write_text(target, text)
    # 写后回读校验：YAML 必须还能解析，且字段真落地。
    # ⚠️ 用**带重复键检测**的 loader（2026-10-03，P2）：裸 safe_load 对重复键静默取
    # 后值 → 一次写坏的目录/值会被"回读通过"放行，而后续读取（如换书取书名）
    # 会拿到另一个值。回读校验的意义就是**抓住这类不一致**，故此处必须严格。
    try:
        back = load_project_yaml(target) or {}
        book = back.get("book") or {}
    except Exception as e:
        return False, "写入后 YAML 解析失败（已备份，请检查 config/project.yaml）: " + str(e)[:120]
    bad = [k for k in applied if isinstance(todo[k], int) and book.get(k) != todo[k]]
    bad += [k for k in applied if isinstance(todo[k], str) and todo[k].strip()
            and str(book.get(k) or "").strip() != todo[k].strip()]
    if bad:
        return False, "写入后回读不一致: " + "、".join(bad)
    return True, "已更新 " + "、".join(applied) + ("；" + "；".join(missed) if missed else "")
