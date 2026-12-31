# -*- coding: utf-8 -*-
"""成品回写（2026-12-27）—— 成品 Word → 词条清单 → 放行 → 三栏审稿 → 库内沙盒。

## 它是什么

作者写完成品作品后，把它的设定按**任选模板**写成词条、审好、放进库内沙盒。
整条线在一个独立模块里，接上现有 `obsidian_bridge` / `sandbox_review` 的边界，
但不改旧通道（`obsidian_postprocess.py`）：

1. **输入快照**：只读成品 `.docx`（python-docx，已在运行依赖里），每次起批把
   源文件字节复制到 `data/writeback/<批次>/source.docx` 并记 sha256；
   按 Heading 1 分章、段落编号，供模型提候选与出处。
2. **模板骨架**：模板目录可配；程序把模板原文解析成“固定行 + 槽位”：
   - frontmatter 的空值 / `null` / `[]` → 槽位；
   - 列表项里的 `字段名：值` → 字段名固定、冒号后的值是槽位；
   - 节内不是字段/标题/引用块头的正文块 → 整个内容槽位；
   - 引用块（callout）头固定，`>` 正文是槽位；
   - 标题行、字段名、callout 头、模板顶部提示 = 固定骨架。
   模型只返回 `{槽位id: 文本}`，程序把值套回模板原文；未填/查不到的地方写
   “（待补充）”。**模板找不到 / 解析不了 / sha256 变了 → 报错，不硬套。**
3. **结构回检**：`recheck()` 按模板骨架逐行匹配草稿：
   - 固定行（标题、字段名、callout 头、固定文本）必须逐字相同、顺序相同；
   - 字段槽位必须是“前缀 + 非空值”；内容槽位必须有内容；
   - 内容槽位不得含标题行；多出固定结构之外的行 → 红；
   - 去掉所有槽位值后，草稿与模板的固定行清单相同（diff = 0）。
4. **两道人工闸**：
   - 清单闸：`released=false` 时草稿文件数为 0；`release_batch()`（用户在界面点
     “放行”）才写草稿；
   - 审核闸：草稿只在墨坊侧，`review_item(..., "approve")` 点通过才写
     `<库>/<沙盒子目录>/<书名>/`（沙盒子目录在 config/writeback.local.yaml 或向导里配）；
     驳回只改状态、留理由。
5. **状态只存墨坊**：`data/writeback/<批次>/manifest.json`；不写进草稿 frontmatter。
   草稿内容变了（sha256 变）自动回 `pending`。
6. **库只读**：任何写入都在沙盒目录里，且必须在库内；配置的正典目录只读不写
   （只读扫描 + 写前路径校验）。本机目录名（正典目录 / 索引目录 / 排除目录）
   只放 gitignored 的 `config/writeback.local.yaml`，不写进源码。
7. **补充已有词条**：读库内现行词条（只读）→ 同一套模板生成整页新稿 +
   与现库词条的 unified diff；旧页字节不动。
8. **修订建议**：文件 / 改前 / 改后 / 理由 / 出处 五项；同队列，通过后只落沙盒。

## 不做什么

- 不自动入库、不自动改库、不编编号 / 不改索引页；不内嵌 Obsidian 的
  query/base/嵌入语法；不做全库图谱；不装新依赖；不存 Key / 不写模型名。
- 模型调用只走 `utils.llm_client.make_client`（engine: dsh / self / 测试 fake）。
- 本模块不做 HTTP 鉴权：写入口的 GUI 双因子与 agent 禁单在域模块与
  `nf_api.do_POST` 里各判一道（与 `/sandbox/review` 同族）。
"""

from __future__ import annotations

import difflib
import hashlib
import json
import os
import re
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from utils.file_io import read_text, write_text

# ---------------------------------------------------------------- 常量

WB_ROOT_REL = "data/writeback"
# 通用默认值（不含任何本机库的私人目录名）；用户自己的目录结构放在
# gitignored 的 `config/writeback.local.yaml`（类比 config/system.local.yaml）。
DEFAULT_SANDBOX_SUBDIR = "rhmf-writeback"
CONFIG_LOCAL_REL = "config/writeback.local.yaml"
PLACEHOLDER = "（待补充）"
STATUS_PENDING = "pending"
STATUS_APPROVED = "approved"
STATUS_REJECTED = "rejected"
STATUS_SKIPPED = "skipped"
STATUS_LABELS = {
    STATUS_PENDING: "待审",
    STATUS_APPROVED: "已通过",
    STATUS_REJECTED: "已驳回",
    STATUS_SKIPPED: "不建",
}
ACTION_LABELS = {"new": "新建词条", "supplement": "补充已有词条", "skip": "不建"}
DECISIONS = ("new", "supplement", "skip")

# 进程内并发放行时共用 batch["model_usage"]；计数/进度都靠这把锁串行。
_USAGE_LOCK = threading.Lock()

BATCH_ID_RE = re.compile(r"^wb-\d{8}-\d{6}-[0-9a-f]{4}$")

HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
CALL_OUT_HEAD_RE = re.compile(r"^\s*>\s*\[![A-Za-z0-9_-]+\][+-]?\s*.*$")
CALL_OUT_RE = re.compile(r"^\s*>\s?.*$")
FIELD_RE = re.compile(r"^(\s*(?:[-*+]|\d+\.)\s+)([^：:]{1,16}?)\s*([：:])\s*(.*)$")
KEY_OK_RE = re.compile(r"^[\w\u4e00-\u9fff ·/\-]+$")
FM_KV_RE = re.compile(r"^(\s*)([^:#\s][^:：]*?)([:：])\s*(.*)$")
FM_LIST_ITEM_RE = re.compile(r"^\s*-\s+\S")
WIKILINK_RE = re.compile(r"!?\[\[([^\]|#]+)(?:#([^\]|]*))?(?:\|([^\]]*))?\]\]")

CATEGORY_TEMPLATE_KEYWORDS = {
    "角色": ("角色",),
    "人物": ("角色",),
    "地点": ("场景", "地点"),
    "场景": ("场景", "地点"),
    "组织": ("组织", "阵营", "势力", "政权"),
    "势力": ("势力", "组织", "阵营", "政权"),
    "阵营": ("阵营", "组织", "势力", "政权"),
    "政权": ("政权", "势力", "组织"),
    "物品": ("物品", "装备"),
    "装备": ("物品", "装备"),
    "书籍": ("书籍",),
    "作品": ("书籍",),
    "事件": ("事件",),
    "历史": ("事件",),
    "规则": ("规则",),
    "计划": ("计划",),
    "图片": ("图片",),
    "音乐": ("音乐",),
    "游戏": ("游戏",),
    "世界": ("世界",),
    "文明": ("文明",),
    "种族": ("种族",),
    "生物": ("生物",),
    "怪物": ("怪物",),
    "地理": ("地理", "星域", "星系", "行星"),
}

CATEGORY_VAULT_KEYWORDS = {
    "角色": ("人物", "角色"),
    "人物": ("人物", "角色"),
    "地点": ("场景", "地点", "地理"),
    "场景": ("场景", "地点", "地理"),
    "组织": ("组织", "势力", "政权", "军事"),
    "势力": ("组织", "势力", "政权", "军事"),
    "阵营": ("组织", "势力", "阵营"),
    "政权": ("政权", "组织", "势力"),
    "物品": ("物品", "装备"),
    "装备": ("物品", "装备"),
    "书籍": ("书籍", "官方作品"),
    "作品": ("书籍", "官方作品"),
    "事件": ("历史事件", "事件"),
    "历史": ("历史事件", "事件"),
    "规则": ("规则", "秩序"),
    "计划": ("计划", "事件"),
    "生物": ("生物", "怪物"),
    "怪物": ("怪物", "生物"),
    "种族": ("种族",),
    "地理": ("地理",),
    "世界": ("地理",),
}


class WritebackError(RuntimeError):
    """成品回写里的业务错误（带可行动中文说明）。"""


class TemplateError(WritebackError):
    """模板找不到 / 解析不了 / sha256 变了。"""


# ---------------------------------------------------------------- 时间 / 哈希

def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def sha256_text(text: str) -> str:
    return hashlib.sha256(str(text or "").encode("utf-8")).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _norm_text(text: Any) -> str:
    return str(text or "").replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff")


def _one_line(value: Any, default: str = "") -> str:
    t = re.sub(r"\s+", " ", str(value if value is not None else "")).strip()
    return t or default


def _frontmatter_yaml_error(text: str) -> str:
    """frontmatter 是否合法 YAML（只查开头 `---` 那一段；没有 frontmatter 不算错）。"""
    raw = _norm_text(text)
    lines = raw.split("\n")
    if not lines or lines[0].strip() != "---":
        return ""
    end = None
    for j in range(1, len(lines)):
        if lines[j].strip() == "---":
            end = j
            break
    if end is None:
        return "frontmatter 没闭合（缺少结尾 ---）"
    fm = "\n".join(lines[1:end]).strip()
    if not fm:
        return ""
    try:
        # 判据与墨坊配置同一份（重复键/语法错都在这里报），不用裸 safe_load。
        from utils.config_io import load_config_text
        data = load_config_text(fm)
    except Exception as e:                                      # noqa: BLE001
        first = (str(e).splitlines() or [""])[0]
        return "frontmatter 不是有效 YAML：%s" % first[:160]
    if data is not None and not isinstance(data, dict):
        return "frontmatter 顶层不是键值对象"
    return ""


# ---------------------------------------------------------------- 模板解析

def _new_slot(slots: List[Dict[str, Any]], kind: str, label: str, hint: str = "",
              prefix: str = "", joiner: str = "") -> str:
    sid = "s%d" % (len(slots) + 1)
    slots.append({"id": sid, "kind": kind, "label": label,
                  "hint": (hint or "")[:400], "prefix": prefix, "joiner": joiner})
    return sid


def _is_field_line(line: str) -> Optional[Tuple[str, str, str]]:
    """列表项 `字段名：值` → (前缀, 字段名, 模板里的值)；不是字段返回 None。

    守则：字段名短、没有标点（只允许中英文、数字、空格、`/`、`·`、`-`）；
    带反引号 / `[[` / 逗号 / 问号的例子行不算字段（它们是内容槽位的一部分）。
    """
    m = FIELD_RE.match(line)
    if not m:
        return None
    key = m.group(2).strip()
    if not key or len(key) > 16 or not KEY_OK_RE.match(key):
        return None
    rest = m.group(4)
    prefix = line[:m.start(4)].rstrip()
    if not prefix:
        return None
    return prefix, key, rest.strip()


def parse_template(text: str, name: str = "") -> Dict[str, Any]:
    """把模板原文解析成 `tokens + slots`。解析不了抛 TemplateError。"""
    raw = _norm_text(text)
    if not raw.strip():
        raise TemplateError("模板是空文件：%s" % (name or "?"))
    lines = raw.split("\n")
    fm_err = _frontmatter_yaml_error(raw)
    if fm_err:
        raise TemplateError("模板 %s：%s" % (name or "?", fm_err))
    tokens: List[Dict[str, Any]] = []
    slots: List[Dict[str, Any]] = []
    current_heading = ""

    def add_fixed(ln: str, heading: bool = False) -> None:
        tokens.append({"kind": "fixed", "text": ln.rstrip(), "heading": bool(heading)})

    def add_blank() -> None:
        tokens.append({"kind": "blank"})

    def append_content_block(block_lines: List[str], kind: str = "content") -> None:
        """连续正文行 → 一个槽位；与上一个内容槽位只隔空行时合并。"""
        last_nonblank = None
        for idx in range(len(tokens) - 1, -1, -1):
            if tokens[idx]["kind"] != "blank":
                last_nonblank = idx
                break
        if (last_nonblank is not None and tokens[last_nonblank]["kind"] == kind
                and all(t["kind"] == "blank" for t in tokens[last_nonblank + 1:])):
            # 合并跨空行的连续正文块，避免相邻内容槽位在回检时边界含糊
            del tokens[last_nonblank + 1:]
            tok = tokens[last_nonblank]
            tok["lines"].extend(block_lines)
            slot = next(s for s in slots if s["id"] == tok["slot"])
            slot["hint"] = ("\n".join(tok["lines"]))[:400]
            return
        sid = _new_slot(slots, kind, current_heading,
                        "\n".join(block_lines)[:400])
        tokens.append({"kind": kind, "slot": sid, "lines": list(block_lines)})

    i = 0
    n = len(lines)
    # ---- frontmatter ----
    if lines and lines[0].strip() == "---":
        fm_end = -1
        for j in range(1, n):
            if lines[j].strip() == "---":
                fm_end = j
                break
        if fm_end < 0:
            raise TemplateError("frontmatter 没闭合（缺少结尾 ---）：%s" % (name or "?"))
        add_fixed("---")
        k = 1
        while k < fm_end:
            ln = lines[k]
            if not ln.strip():
                add_blank()
                k += 1
                continue
            if ln.lstrip().startswith(("-", "*")):
                add_fixed(ln)
                k += 1
                continue
            m = FM_KV_RE.match(ln)
            if m:
                key = m.group(2).strip()
                colon = m.group(3)
                val = m.group(4).strip()
                prefix = m.group(1) + m.group(2).strip() + colon
                if val in ("", "null", "~", "[]", '""', "''"):
                    # 2026-12-30：空值键紧跟块列表（如 tags: 换行 - 模板文件）时，
                    # 那是这个键的值本身（模板固定内容），不是空槽位。整块原样保留；
                    # 否则模型填的 inline 列表会和块列表项拼成非法 YAML。
                    j = k + 1
                    while j < fm_end and FM_LIST_ITEM_RE.match(lines[j]):
                        j += 1
                    if j > k + 1:
                        add_fixed(ln)
                        for q in range(k + 1, j):
                            add_fixed(lines[q])
                        k = j
                        continue
                    sid = _new_slot(slots, "fm", key, val, prefix=prefix, joiner=" ")
                    tokens.append({"kind": "fm", "slot": sid, "prefix": prefix,
                                   "key": key, "joiner": " "})
                else:
                    add_fixed(ln)
            else:
                add_fixed(ln)
            k += 1
        add_fixed("---")
        i = fm_end + 1
    else:
        i = 0

    # ---- 正文 ----
    seen_heading = False
    while i < n:
        ln = lines[i]
        if not ln.strip():
            add_blank()
            i += 1
            continue
        hm = HEADING_RE.match(ln)
        if hm:
            current_heading = hm.group(2).strip()
            add_fixed(ln, heading=True)
            seen_heading = True
            i += 1
            continue
        if not seen_heading:
            add_fixed(ln)
            i += 1
            continue
        # callout 头固定
        if CALL_OUT_HEAD_RE.match(ln):
            add_fixed(ln)
            i += 1
            continue
        # callout 正文 → 一个 callout 槽位
        if CALL_OUT_RE.match(ln):
            block = []
            while i < n and CALL_OUT_RE.match(lines[i]) and not CALL_OUT_HEAD_RE.match(lines[i]):
                block.append(lines[i].rstrip())
                i += 1
            append_content_block(block, kind="callout")
            continue
        ft = _is_field_line(ln)
        if ft:
            prefix, key, val = ft
            sid = _new_slot(slots, "field", key, val, prefix=prefix)
            tokens.append({"kind": "field", "slot": sid, "prefix": prefix,
                           "key": key, "hint": val})
            i += 1
            continue
        # 其余正文 → 内容槽位（直到空行 / 标题 / callout / 字段行）
        block = []
        while i < n:
            ln2 = lines[i]
            if not ln2.strip() or HEADING_RE.match(ln2):
                break
            if CALL_OUT_HEAD_RE.match(ln2) or CALL_OUT_RE.match(ln2):
                break
            if _is_field_line(ln2):
                break
            block.append(ln2.rstrip())
            i += 1
        if block:
            append_content_block(block, kind="content")
        else:
            # 理论上到不了这里（上面每种都处理了）；防死循环
            add_fixed(ln)
            i += 1

    # ---- 空节补隐式内容槽位（有标题没正文的节也要能填）----
    heading_idx = [k for k, t in enumerate(tokens) if t["kind"] == "fixed" and t.get("heading")]
    inject_after = []
    for pos, k in enumerate(heading_idx):
        nxt = heading_idx[pos + 1] if pos + 1 < len(heading_idx) else len(tokens)
        body = tokens[k + 1:nxt]
        has_body = any(t["kind"] in ("field", "fm", "content", "callout") for t in body) or any(
            t["kind"] == "fixed" and not t.get("heading") for t in body)
        if not has_body:
            inject_after.append(k)
    if inject_after:
        out_tokens: List[Dict[str, Any]] = []
        for k, tok in enumerate(tokens):
            out_tokens.append(tok)
            if k in inject_after:
                label = tok["text"].lstrip("#").strip()
                sid = _new_slot(slots, "content", label, "")
                out_tokens.append({"kind": "content", "slot": sid, "lines": []})
        tokens = out_tokens

    # 只要能从模板原文里切出至少一个槽位，就认；没有标题行的纯 frontmatter 模板
    # （例：资料收藏模板）也是合法模板 —— 但不能一个槽位都没有（那是解析不了）。
    if not any(t["kind"] in ("fm", "field", "content", "callout") for t in tokens):
        raise TemplateError("模板里一个可填的槽位都没有（解析不了）：%s" % (name or "?"))

    clean_slots = [{"id": s["id"], "kind": s["kind"], "label": s["label"],
                    "hint": s["hint"]} for s in slots]
    return {"name": name, "text": raw, "tokens": tokens, "slots": clean_slots}


def validate_slot_values(tpl: Dict[str, Any], values: Dict[str, Any]) -> List[str]:
    """槽位值校验：字段槽位单行；内容槽位不得含标题行（会改结构）。"""
    errors: List[str] = []
    for tok in tpl["tokens"]:
        k = tok["kind"]
        if k in ("field", "fm"):
            v = (values or {}).get(tok["slot"])
            if v is not None and "\n" in str(v).strip():
                errors.append("槽位 %s（%s）只能写一行" % (tok["slot"], tok.get("key", "")))
        elif k in ("content", "callout"):
            v = (values or {}).get(tok["slot"])
            if v is None:
                continue
            for line in _norm_text(v).split("\n"):
                s = line.strip()
                if HEADING_RE.match(s):
                    errors.append("槽位 %s 里不能写标题行（会改变模板结构）" % tok["slot"])
                    break
                if s.startswith(">") or re.match(r"^\[![A-Za-z0-9_-]+\]", s):
                    errors.append(
                        "槽位 %s 里不能写引用块/引用块头（程序会统一加 >，"
                        "写了会变成嵌套引用块）" % tok["slot"])
                    break
    return errors


def render_with_values(tpl: Dict[str, Any], values: Optional[Dict[str, Any]] = None) -> str:
    """把槽位值套回模板原文。缺的槽位写“（待补充）”；结构一行不动。"""
    vals = values or {}
    errors = validate_slot_values(tpl, vals)
    if errors:
        raise WritebackError("槽位值不合法：" + "；".join(errors[:4]))

    def slot_text(tok: Dict[str, Any]) -> str:
        v = vals.get(tok["slot"])
        if v is None or not str(v).strip():
            return ""
        return str(v)

    out: List[str] = []
    prev = ""

    def ensure_blank() -> None:
        if out and out[-1] != "":
            out.append("")

    for tok in tpl["tokens"]:
        k = tok["kind"]
        if k == "blank":
            continue
        if k == "fixed":
            txt = tok["text"].rstrip()
            if tok.get("heading"):
                ensure_blank()
                out.append(txt)
                prev = "heading"
            elif txt == "---":
                out.append(txt)
                prev = "fm"
            elif CALL_OUT_HEAD_RE.match(txt):
                if prev in ("heading", "content", "callout", "field", "fixed", "fm"):
                    ensure_blank()
                out.append(txt)
                prev = "callout_header"
            else:
                if prev == "heading":
                    ensure_blank()
                out.append(txt)
                prev = "fixed"
        elif k in ("field", "fm"):
            v = _one_line(vals.get(tok["slot"]))
            if not v:
                v = PLACEHOLDER
            if k == "field":
                if prev in ("heading", "callout", "callout_header"):
                    ensure_blank()
                out.append(tok["prefix"] + v)
                prev = "field"
            else:
                out.append(tok["prefix"] + " " + v)
                prev = "fm"
        elif k == "content":
            v = slot_text(tok).strip("\n")
            if not v.strip():
                v = PLACEHOLDER
            ensure_blank()
            for line in _norm_text(v).split("\n"):
                out.append(line.rstrip())
            prev = "content"
        elif k == "callout":
            v = slot_text(tok).strip("\n")
            if not v.strip():
                v = PLACEHOLDER
            if prev != "callout_header":
                ensure_blank()
            for line in _norm_text(v).split("\n"):
                out.append(("> " + line).rstrip() if line.strip() else ">")
            prev = "callout"
    while out and out[-1] == "":
        out.pop()
    return "\n".join(out) + "\n"


def _match_draft(draft_text: str, tpl: Dict[str, Any]) -> Dict[str, Any]:
    """按模板骨架逐行匹配草稿。返回 {ok, errors, skeleton, template_skeleton}。"""
    draft_lines = [ln.rstrip() for ln in _norm_text(draft_text).split("\n") if ln.strip() != ""]
    tokens = [t for t in tpl["tokens"] if t["kind"] != "blank"]
    template_skeleton: List[str] = []
    for tok in tokens:
        if tok["kind"] == "fixed":
            template_skeleton.append(tok["text"].rstrip())
        elif tok["kind"] in ("fm", "field"):
            template_skeleton.append(tok["prefix"].rstrip())

    def line_matches(tok: Dict[str, Any], line: str) -> bool:
        if tok["kind"] == "fixed":
            return line.rstrip() == tok["text"].rstrip()
        if tok["kind"] in ("fm", "field"):
            return line.startswith(tok["prefix"]) and line[len(tok["prefix"]):].strip() != ""
        return False

    from functools import lru_cache

    @lru_cache(maxsize=None)
    def match_from(ti: int, di: int) -> Tuple[bool, str]:
        """从 tokens[ti] / draft_lines[di] 往后匹配；返回是否成功与失败原因。

        内容块 / 引用块可能有歧义：槽位值里若出现与“下一个字段/固定行”同前缀的行，
        贪心会把它错认成模板骨架而报“一节没有内容”。这里用回溯枚举内容块边界，
        让后面的固定结构决定真正的切分；同一条链路失败会被缓存，避免指数级重试。
        """
        if ti == len(tokens):
            if di == len(draft_lines):
                return True, ""
            return False, "草稿多出固定结构之外的行：“%s”" % draft_lines[di][:60]
        tok = tokens[ti]
        k = tok["kind"]
        if k == "fixed":
            if di >= len(draft_lines):
                return False, "缺少固定行：“%s”" % tok["text"][:60]
            if draft_lines[di].rstrip() != tok["text"].rstrip():
                return False, ("第 %d 行应为固定行“%s”，实际是“%s”"
                               % (di + 1, tok["text"][:60], draft_lines[di][:60]))
            return match_from(ti + 1, di + 1)
        if k in ("fm", "field"):
            if di >= len(draft_lines):
                return False, "缺少字段：“%s”" % tok["prefix"]
            ln = draft_lines[di]
            if not ln.startswith(tok["prefix"]) or ln[len(tok["prefix"]):].strip() == "":
                return False, ("第 %d 行应为字段“%s+值”，实际是“%s”"
                               % (di + 1, tok["prefix"], ln[:60]))
            return match_from(ti + 1, di + 1)
        if k == "content":
            end_limit = len(draft_lines)
            for e in range(di, len(draft_lines)):
                if HEADING_RE.match(draft_lines[e]):
                    end_limit = e
                    break
            if end_limit <= di:
                return False, "“%s”一节没有内容（缺内容应写“%s”）" % (
                    tok.get("label") or "?", PLACEHOLDER)
            last_err = ""
            for cut in range(end_limit, di, -1):
                ok, err = match_from(ti + 1, cut)
                if ok:
                    return True, ""
                last_err = err or last_err
            return False, last_err or ("“%s”一节没有内容（缺内容应写“%s”）" % (
                tok.get("label") or "?", PLACEHOLDER))
        if k == "callout":
            end = di
            while end < len(draft_lines):
                ln = draft_lines[end]
                if not CALL_OUT_RE.match(ln) or CALL_OUT_HEAD_RE.match(ln):
                    break
                end += 1
            if end <= di:
                return False, "引用块没有内容（缺内容应写“%s”）" % PLACEHOLDER
            last_err = ""
            for cut in range(end, di, -1):
                ok, err = match_from(ti + 1, cut)
                if ok:
                    return True, ""
                last_err = err or last_err
            return False, last_err or ("引用块没有内容（缺内容应写“%s”）" % PLACEHOLDER)
        return False, "模板里有无法识别的结构：%s" % k

    ok, err = match_from(0, 0)
    errors: List[str] = [] if ok else [err]
    return {"ok": ok, "errors": errors, "skeleton": list(template_skeleton) if ok else [],
            "template_skeleton": template_skeleton}


def recheck(draft_text: str, tpl: Dict[str, Any]) -> Dict[str, Any]:
    """结构回检：草稿删掉槽位内容后与模板原文逐字相同（diff = 0），
    且 frontmatter 必须是合法 YAML → ok。"""
    res = _match_draft(draft_text, tpl)
    errors = list(res["errors"]) if not res["ok"] else []
    if not errors:
        ferr = _frontmatter_yaml_error(draft_text)
        if ferr:
            errors.append(ferr)
    return {"ok": not errors, "errors": errors,
            "diff_lines": 0 if not errors else max(1, len(errors))}


def strip_slots(draft_text: str, tpl: Dict[str, Any]) -> List[str]:
    """把草稿里的槽位内容删掉，返回固定行清单（给“diff = 0”判据用）。"""
    return _match_draft(draft_text, tpl)["skeleton"]


def template_skeleton(tpl: Dict[str, Any]) -> List[str]:
    out: List[str] = []
    for tok in tpl["tokens"]:
        if tok["kind"] == "fixed":
            out.append(tok["text"].rstrip())
        elif tok["kind"] in ("fm", "field"):
            out.append(tok["prefix"].rstrip())
    return out


# ---------------------------------------------------------------- 模板文件

def _safe_template_rel(template_dir: Path, name: str) -> Path:
    raw = str(name or "").strip().replace("\\", "/")
    if not raw:
        raise TemplateError("没选模板文件")
    if raw.startswith("/") or (len(raw) > 1 and raw[1] == ":") or ".." in raw.split("/"):
        raise TemplateError("模板文件名非法：%s" % name)
    p = (template_dir / raw).resolve()
    try:
        p.relative_to(template_dir.resolve())
    except ValueError:
        raise TemplateError("模板必须位于模板目录内：%s" % name)
    if not p.is_file():
        raise TemplateError("模板文件不存在：%s" % name)
    return p


def load_template(template_dir: Any, filename: str) -> Tuple[Dict[str, Any], str]:
    """读模板文件 → (parse_template, sha256)。找不到 / 解析不了抛 TemplateError。"""
    tdir = Path(str(template_dir or "")).expanduser()
    if not str(template_dir or "").strip() or not tdir.is_dir():
        raise TemplateError("模板目录不存在：%s" % (template_dir or "（空）"))
    p = _safe_template_rel(tdir, filename)
    try:
        text = read_text(p)
    except Exception as e:  # noqa: BLE001
        raise TemplateError("模板读不了（编码不认）：%s（%s）" % (filename, e))
    tpl = parse_template(text, name=str(filename))
    return tpl, sha256_file(p)


def list_template_files(template_dir: Any) -> List[str]:
    tdir = Path(str(template_dir or "")).expanduser()
    if not str(template_dir or "").strip() or not tdir.is_dir():
        return []
    out = []
    for p in sorted(tdir.rglob("*.md")):
        if any(part.startswith(".") for part in p.relative_to(tdir).parts):
            continue
        out.append(p.relative_to(tdir).as_posix())
    return out


def suggest_template(category: str, template_names: List[str],
                     name: str = "", note: str = "") -> str:
    cat = str(category or "").strip()
    keys = CATEGORY_TEMPLATE_KEYWORDS.get(cat)
    if not keys:
        for k, v in CATEGORY_TEMPLATE_KEYWORDS.items():
            if k in cat:
                keys = v
                break
    keys = keys or ()
    minor = ("次要" in cat) or ("次要" in str(note or "")) or ("配角" in cat)

    def score(n: str) -> int:
        s = 0
        for key in keys:
            if key in n:
                s += 10
        if "轻量化" in n:
            s += 4 if minor else -4
        if "模板" in n:
            s += 1
        return s

    ranked = sorted(template_names, key=lambda x: (-score(x), len(x), x))
    if ranked and score(ranked[0]) > 0:
        return ranked[0]
    return ""


# ---------------------------------------------------------------- docx 读取

def read_docx_source(path: Any) -> Dict[str, Any]:
    """读 .docx 为带章/段编号的段落表。不写盘。"""
    p = Path(str(path or ""))
    if not str(path or "").strip() or not p.is_file():
        raise WritebackError("成品 Word 不存在：%s" % (path or "（空）"))
    try:
        import docx
        doc = docx.Document(str(p))
    except Exception as e:  # noqa: BLE001
        raise WritebackError("这份 Word 读不了（不是有效的 .docx？）：%s" % e)
    paragraphs: List[Dict[str, Any]] = []
    chapters: List[str] = []
    chapter = ""
    for idx, para in enumerate(doc.paragraphs):
        text = (para.text or "").strip()
        if not text:
            continue
        style = ""
        try:
            style = str(para.style.name or "") if para.style is not None else ""
        except Exception:  # noqa: BLE001
            style = ""
        if re.match(r"^(?:Heading|标题)\s*1\b", style):
            chapter = text
            chapters.append(text)
            paragraphs.append({"index": idx, "chapter": chapter, "text": text,
                               "heading": True, "style": style})
            continue
        paragraphs.append({"index": idx, "chapter": chapter or "卷首",
                           "text": text, "heading": False, "style": style})
    body = [x for x in paragraphs if not x["heading"]]
    if not body:
        raise WritebackError("这份 Word 里没有可读的正文段落")
    full_text = "\n".join(x["text"] for x in body)
    return {"paragraphs": paragraphs, "chapters": chapters,
            "chars": len(full_text), "paragraph_count": len(paragraphs)}


def render_source_for_model(source: Dict[str, Any], max_chars: int = 80000) -> str:
    out = []
    total = 0
    for p in source.get("paragraphs", []):
        line = "[章：%s｜段：%d] %s" % (p.get("chapter") or "卷首", p.get("index"), p.get("text"))
        if total + len(line) > max_chars:
            out.append("……（源文过长，已截断；完整快照见 source.docx）")
            break
        out.append(line)
        total += len(line) + 1
    return "\n".join(out)


def _norm_quote(text: Any) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def validate_basis(source: Dict[str, Any], raw_basis: Any) -> Tuple[List[Dict[str, Any]], int]:
    """校验模型给的出处：引文必须逐字命中正文段落（空白折叠后）。

    返回（有效依据列表, 失效条数）。段落编号/章名以**实际命中的段落**为准。
    """
    valid: List[Dict[str, Any]] = []
    dropped = 0
    if not isinstance(raw_basis, list):
        return valid, 0
    for b in raw_basis:
        if not isinstance(b, dict):
            dropped += 1
            continue
        quote = _norm_quote(b.get("quote"))
        if not quote:
            dropped += 1
            continue
        hit = None
        want_idx = b.get("paragraph")
        try:
            want_idx = int(want_idx) if want_idx is not None else None
        except (TypeError, ValueError):
            want_idx = None
        if want_idx is not None:
            for p in source.get("paragraphs", []):
                if p.get("index") == want_idx and quote in _norm_quote(p.get("text")):
                    hit = p
                    break
        if hit is None:
            for p in source.get("paragraphs", []):
                if quote in _norm_quote(p.get("text")):
                    hit = p
                    break
        if hit is None:
            dropped += 1
            continue
        valid.append({"chapter": hit.get("chapter") or "卷首",
                      "paragraph": hit.get("index"),
                      "quote": str(b.get("quote") or "").strip()[:300]})
        if len(valid) >= 8:
            break
    return valid, dropped


# ---------------------------------------------------------------- 库（只读）

def _frontmatter_map(text: str) -> Dict[str, Any]:
    """只解析 frontmatter 的 key: value / 列表（aliases/title 用），不写。"""
    src = _norm_text(text)
    lines = src.split("\n")
    if not lines or lines[0].strip() != "---":
        return {}
    end = -1
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            end = i
            break
    if end < 0:
        return {}
    fm: Dict[str, Any] = {}
    cur = None
    for ln in lines[1:end]:
        if not ln.strip():
            continue
        m = re.match(r"^([^\s:#][^:：]*?)\s*[:：]\s*(.*)$", ln)
        if m:
            cur = m.group(1).strip()
            val = m.group(2).strip()
            if val == "":
                fm[cur] = []
            elif val.startswith("[") and val.endswith("]"):
                fm[cur] = [x.strip().strip("'\"") for x in val[1:-1].split(",") if x.strip()]
            else:
                fm[cur] = val.strip("'\"")
        elif cur is not None and ln.strip().startswith("-"):
            if not isinstance(fm.get(cur), list):
                fm[cur] = []
            fm[cur].append(ln.strip()[1:].strip().strip("'\""))
    return fm


def _aliases_of(fm: Dict[str, Any]) -> List[str]:
    raw = fm.get("aliases") or fm.get("alias") or []
    if isinstance(raw, str):
        raw = [x.strip().strip("'\"") for x in re.split(r"[,，、]", raw.strip("[]"))]
    out = []
    for a in raw or []:
        s = str(a).strip().strip("'\"")
        if s and s.lower() not in ("null", "none"):
            out.append(s)
    return out


def _norm_name(s: Any) -> str:
    return re.sub(r"\s+", "", str(s or "")).strip().lower()


def load_defaults(root: Any) -> Dict[str, Any]:
    """读 `config/writeback.local.yaml`（gitignored 的用户本机目录设置）。

    支持的键（都在 `writeback:` 段下）：
      vault / template_dir / sandbox_subdir / canonical_dirs / exclude_dirs / index_dir
    没有这个文件或读不到 → 用通用默认（不猜用户目录名）。
    """
    out = {"vault": "", "template_dir": "", "sandbox_subdir": DEFAULT_SANDBOX_SUBDIR,
           "canonical_dirs": [], "exclude_dirs": [], "index_dir": ""}
    p = Path(str(root or ".")).resolve() / CONFIG_LOCAL_REL
    if not p.is_file():
        return out
    try:
        from utils.config_io import load_config_yaml
        data = load_config_yaml(str(p)) or {}
        raw = data.get("writeback") if isinstance(data, dict) else {}
        if not isinstance(raw, dict):
            raw = {}
    except Exception:  # noqa: BLE001
        return out

    def _str(k):
        return str(raw.get(k) or "").strip()

    def _list(k):
        v = raw.get(k) or []
        if isinstance(v, str):
            v = [v]
        return [str(x).strip().strip("/") for x in v if str(x).strip()]

    out["vault"] = _str("vault")
    out["template_dir"] = _str("template_dir")
    out["sandbox_subdir"] = _str("sandbox_subdir") or DEFAULT_SANDBOX_SUBDIR
    out["canonical_dirs"] = _list("canonical_dirs")
    out["exclude_dirs"] = _list("exclude_dirs")
    out["index_dir"] = _str("index_dir").strip("/")
    return out


def _excluded(rel: str, exclude_dirs: Optional[List[str]]) -> bool:
    for d in exclude_dirs or []:
        d = str(d).strip().strip("/").replace("\\", "/")
        if d and (rel == d or rel.startswith(d + "/")):
            return True
    return False


def _iter_vault_md(vault: Path, canonical_dir_names: Optional[List[str]] = None,
                   exclude_dirs: Optional[List[str]] = None):
    """按配置遍历库内 .md（hidden 一律跳过；exclude_dirs 按相对路径前缀排除）。"""
    roots = []
    for d in canonical_dir_names or []:
        p = vault / str(d).strip("/")
        if p.is_dir():
            roots.append(p)
    if not roots:
        roots = [vault]
    for base in roots:
        for p in sorted(base.rglob("*.md")):
            try:
                rel = p.relative_to(vault).as_posix()
            except ValueError:
                continue
            parts = rel.split("/")
            if any(part.startswith(".") for part in parts):
                continue
            if _excluded(rel, exclude_dirs):
                continue
            yield p, rel


def scan_vault_entries(vault: Any, with_text: bool = False,
                       canonical_dirs: Optional[List[str]] = None,
                       exclude_dirs: Optional[List[str]] = None) -> List[Dict[str, Any]]:
    """只读扫描库内词条（配置了 canonical_dirs 就只扫那几个目录）。"""
    vp = Path(str(vault or ""))
    if not str(vault or "").strip() or not vp.is_dir():
        return []
    entries: List[Dict[str, Any]] = []
    for p, rel in _iter_vault_md(vp, canonical_dirs, exclude_dirs):
        try:
            text = read_text(p)
        except Exception:  # noqa: BLE001
            continue
        fm = _frontmatter_map(text)
        entries.append({
            "name": p.stem,
            "path": rel,
            "title": str(fm.get("标题") or fm.get("title") or ""),
            "aliases": _aliases_of(fm),
            "canonical": True,
            "chars": len(text),
            **({"text": text} if with_text else {}),
        })
    return entries


def lookup_library(entries: List[Dict[str, Any]], name: str) -> Dict[str, Any]:
    key = _norm_name(name)
    if not key:
        return {"exists": False, "path": "", "aliases": [], "title": ""}
    hits = []
    for e in entries:
        names = [_norm_name(e.get("name")), _norm_name(e.get("title"))]
        names += [_norm_name(a) for a in (e.get("aliases") or [])]
        if key in names:
            hits.append(e)
    if not hits:
        return {"exists": False, "path": "", "aliases": [], "title": ""}
    hits.sort(key=lambda e: (len(e.get("path", "")), e.get("path", "")))
    hit = hits[0]
    return {"exists": True, "path": hit["path"], "aliases": list(hit.get("aliases") or []),
            "title": hit.get("title") or hit.get("name") or ""}


def read_vault_page(vault: Any, rel_path: str,
                    canonical_dirs: Optional[List[str]] = None) -> Dict[str, Any]:
    """只读读库内一页（拒绝绝对路径 / .. / 库外）。"""
    vp = Path(str(vault or ""))
    if not str(vault or "").strip() or not vp.is_dir():
        raise WritebackError("库路径不存在：%s" % (vault or "（空）"))
    rel = str(rel_path or "").strip().replace("\\", "/")
    if not rel or rel.startswith("/") or (len(rel) > 1 and rel[1] == ":") or ".." in rel.split("/"):
        raise WritebackError("页路径非法：%s" % rel_path)
    p = (vp / rel).resolve()
    try:
        p.relative_to(vp.resolve())
    except ValueError:
        raise WritebackError("页必须在库内：%s" % rel_path)
    if not p.is_file():
        raise WritebackError("库里没有这一页：%s" % rel)
    text = read_text(p)
    headings = []
    in_code = False
    for _idx, ln in enumerate(_norm_text(text).split("\n")):
        if ln.strip().startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            continue
        m = HEADING_RE.match(ln)
        if m:
            headings.append({"level": len(m.group(1)), "text": m.group(2).strip(),
                             "anchor": "h-%d" % len(headings)})
    fm = _frontmatter_map(text)
    canon = True if not canonical_dirs else any(
        rel == str(d).strip("/") or rel.startswith(str(d).strip("/") + "/")
        for d in canonical_dirs)
    return {"path": rel, "name": p.stem, "title": str(fm.get("标题") or fm.get("title") or ""),
            "aliases": _aliases_of(fm), "content": text, "headings": headings,
            "canonical": canon}


def resolve_vault_target(vault: Any, target: str,
                         entries: Optional[List[Dict[str, Any]]] = None,
                         canonical_dirs: Optional[List[str]] = None,
                         exclude_dirs: Optional[List[str]] = None) -> Optional[Dict[str, Any]]:
    """按文件名 / 标题 / 别名 解析 [[目标]]（不写）。找不到返回 None。"""
    t = str(target or "").strip()
    if not t:
        return None
    entries = entries if entries is not None else scan_vault_entries(
        vault, canonical_dirs=canonical_dirs, exclude_dirs=exclude_dirs)
    key = _norm_name(t)
    hits = []
    for e in entries:
        names = [_norm_name(e.get("name")), _norm_name(e.get("title"))]
        names += [_norm_name(a) for a in (e.get("aliases") or [])]
        if key in names:
            hits.append(e)
    if not hits:
        return None
    hits.sort(key=lambda e: (len(e.get("path", "")), e.get("path", "")))
    return hits[0]


def search_vault(vault: Any, query: str, limit: int = 30,
                 exclude_dirs: Optional[List[str]] = None,
                 canonical_dirs: Optional[List[str]] = None) -> List[Dict[str, Any]]:
    """全库只读搜索（跳过隐藏目录与配置里排除的目录）。"""
    q = str(query or "").strip()
    if not q:
        return []
    vp = Path(str(vault or ""))
    if not str(vault or "").strip() or not vp.is_dir():
        return []
    ql = q.lower()
    out: List[Dict[str, Any]] = []
    canon_prefixes = [str(d).strip("/") for d in (canonical_dirs or [])]
    for p in vp.rglob("*.md"):
        rel = p.relative_to(vp).as_posix()
        parts = rel.split("/")
        if any(part.startswith(".") for part in parts):
            continue
        if _excluded(rel, exclude_dirs):
            continue
        name_hit = ql in p.stem.lower() or ql in rel.lower()
        text = ""
        try:
            text = read_text(p)
        except Exception:  # noqa: BLE001
            if not name_hit:
                continue
        snippet = ""
        if name_hit:
            snippet = "文件名命中"
        else:
            idx = text.lower().find(ql)
            if idx < 0:
                continue
            start = max(0, idx - 24)
            snippet = re.sub(r"\s+", " ", text[start:idx + len(q) + 48]).strip()
        out.append({"path": rel, "name": p.stem, "snippet": snippet[:120],
                    "canonical": (not canon_prefixes) or any(
                        rel == c or rel.startswith(c + "/") for c in canon_prefixes)})
        if len(out) >= limit:
            break
    out.sort(key=lambda x: (not x["canonical"], len(x["path"])))
    return out


def vault_context(vault: Any, item: Dict[str, Any], limit: int = 20,
                  canonical_dirs: Optional[List[str]] = None,
                  exclude_dirs: Optional[List[str]] = None,
                  index_dir: str = "") -> Dict[str, Any]:
    """审稿右栏的只读上下文：同一类别已有 + 索引页 + 现库词条（补充时）。"""
    vp = Path(str(vault or ""))
    entries = scan_vault_entries(vp, canonical_dirs=canonical_dirs,
                                 exclude_dirs=exclude_dirs)
    cat = str(item.get("category") or "其他")
    keys = CATEGORY_VAULT_KEYWORDS.get(cat) or ()
    same = []
    if keys:
        for e in entries:
            if any(k in e["path"] for k in keys):
                same.append({"path": e["path"], "name": e["name"]})
    if not same:
        for e in entries:
            if cat and cat in e["path"]:
                same.append({"path": e["path"], "name": e["name"]})
    if not same:
        same = [{"path": e["path"], "name": e["name"]} for e in entries[:limit]]
    same = same[:limit]
    index_root = (vp / index_dir) if str(index_dir or "").strip() else None
    indexes = []
    if index_root is not None and index_root.is_dir():
        for p in sorted(index_root.glob("*.md")):
            indexes.append({"path": p.relative_to(vp).as_posix(), "name": p.stem,
                            "recommended": bool(keys and any(k in p.stem for k in keys))})
        indexes.sort(key=lambda x: (not x["recommended"], x["name"]))
    existing = None
    lib = item.get("library") or {}
    if lib.get("exists") and lib.get("path"):
        try:
            existing = read_vault_page(vp, lib["path"], canonical_dirs=canonical_dirs)
        except WritebackError:
            existing = None
    return {"existing": existing, "same_category": same, "indexes": indexes,
            "vault_configured": bool(str(vault or "").strip() and vp.is_dir())}


# ---------------------------------------------------------------- 批次存储

def _wb_root(root: Any) -> Path:
    return Path(str(root or ".")).resolve() / WB_ROOT_REL


def _batch_dir(root: Any, batch_id: str) -> Path:
    if not BATCH_ID_RE.match(str(batch_id or "")):
        raise WritebackError("批次号不合法：%s" % batch_id)
    return _wb_root(root) / batch_id


def _manifest_path(root: Any, batch_id: str) -> Path:
    return _batch_dir(root, batch_id) / "manifest.json"


def _load_manifest(root: Any, batch_id: str) -> Dict[str, Any]:
    p = _manifest_path(root, batch_id)
    if not p.is_file():
        raise WritebackError("找不到这个回写批次：%s" % batch_id)
    try:
        return json.loads(read_text(p))
    except Exception as e:  # noqa: BLE001
        raise WritebackError("批次清单坏了（JSON 读不了）：%s" % e)


def _save_manifest(root: Any, m: Dict[str, Any]) -> None:
    m["updated_at"] = _now()
    write_text(_manifest_path(root, m["batch_id"]),
               json.dumps(m, ensure_ascii=False, indent=2))


RELEASE_PROGRESS_REL = "release_progress.json"


def _release_progress_path(bdir: Path) -> Path:
    return bdir / RELEASE_PROGRESS_REL


def _write_release_progress(bdir: Path, data: Dict[str, Any]) -> None:
    """放行过程进度（界面轮询用；失败不连累放行本身）。"""
    try:
        write_text(_release_progress_path(bdir), json.dumps(data, ensure_ascii=False))
    except Exception:                                   # noqa: BLE001
        pass


def _read_release_progress(bdir: Path) -> Dict[str, Any]:
    p = _release_progress_path(bdir)
    if not p.is_file():
        return {}
    try:
        data = json.loads(read_text(p))
        return data if isinstance(data, dict) else {}
    except Exception:                                   # noqa: BLE001
        return {}


def _new_batch_id() -> str:
    import uuid
    return "wb-" + datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]


def _safe_name(name: Any) -> str:
    s = re.sub(r"[\\/:*?\"<>|\r\n\t]+", "_", str(name or "").strip())
    s = s.strip(" .")
    if not s or s in (".", ".."):
        s = "未命名"
    return s[:80]


def _resolve_sandbox(vault: str, sandbox_subdir: str, book: str,
                     canonical_dirs: Optional[List[str]] = None) -> Dict[str, str]:
    """算出沙盒落点并校验“必须在库内、不得落在正典目录”。"""
    vraw = str(vault or "").strip()
    if not vraw:
        raise WritebackError("没配库路径：回写不会替你猜一个路径")
    vp = Path(vraw).expanduser().resolve()
    if not vp.is_dir():
        raise WritebackError("库路径不存在：%s" % vp)
    sub = str(sandbox_subdir or DEFAULT_SANDBOX_SUBDIR).strip().replace("\\", "/").strip("/")
    if not sub:
        raise WritebackError("沙盒子目录不能为空")
    if sub.startswith("/") or (len(sub) > 1 and sub[1] == ":") or ".." in sub.split("/"):
        raise WritebackError("沙盒子目录非法：%s" % sub)
    root = (vp / sub).resolve()
    try:
        root.relative_to(vp)
    except ValueError:
        raise WritebackError("沙盒必须在库内：%s 不在 %s 下" % (root, vp))
    canon = [str(d).strip("/").replace("\\", "/") for d in (canonical_dirs or []) if str(d).strip()]
    rel_sub = root.relative_to(vp).as_posix()
    if any(rel_sub == c or rel_sub.startswith(c + "/") or c.startswith(rel_sub + "/") for c in canon):
        raise WritebackError("沙盒不能落在正典目录里（只读）")
    if root == vp:
        raise WritebackError("沙盒不能是库根目录")
    book_dir = (root / _safe_name(book)).resolve()
    try:
        book_dir.relative_to(root)
    except ValueError:
        raise WritebackError("书名非法：%s" % book)
    return {"vault": str(vp), "sandbox_root": str(root), "book_dir": str(book_dir),
            "subdir": sub, "book": _safe_name(book)}


# ---------------------------------------------------------------- 只读预检（2026-12-31）

def preview_batch_inputs(root: Any, docx_path: str = "", template_dir: str = "",
                         vault: str = "", sandbox_subdir: str = "",
                         book_name: str = "") -> Dict[str, Any]:
    """起批前只读预检：选中的文件 / 目录能不能用、里面有什么。

    不写盘、不调模型。与 `create_batch` 共用同一批判据
    （`load_defaults` / `list_template_files` / `read_docx_source` / `_resolve_sandbox`），
    界面预览与真起批看到的必须是同一件事，不另写一套校验。
    """
    root_p = Path(str(root or ".")).resolve()
    defaults = load_defaults(root_p)
    local_cfg = root_p / CONFIG_LOCAL_REL
    raw = {
        "docx_path": str(docx_path or "").strip(),
        "template_dir": str(template_dir or "").strip(),
        "vault": str(vault or "").strip(),
        "sandbox_subdir": str(sandbox_subdir or "").strip(),
        "book_name": str(book_name or "").strip(),
    }
    t_raw = raw["template_dir"] or defaults["template_dir"]
    v_raw = raw["vault"] or defaults["vault"]
    sub_raw = raw["sandbox_subdir"] or defaults["sandbox_subdir"]
    problems: List[Dict[str, str]] = []

    def add(field: str, level: str, message: str) -> None:
        problems.append({"field": field, "level": level, "message": message})

    # ---- 成品 Word
    docx = {"path": raw["docx_path"], "given": bool(raw["docx_path"]), "exists": False,
            "is_file": False, "name": "", "bytes": 0, "book_guess": "",
            "chapters": [], "paragraph_count": 0, "chars": 0, "error": ""}
    if raw["docx_path"]:
        src_p = Path(raw["docx_path"]).expanduser()
        if not src_p.exists():
            docx["error"] = "找不到这个文件：%s" % src_p
            add("docx_path", "block", docx["error"])
        elif not src_p.is_file():
            docx["error"] = "这不是一个文件：%s" % src_p
            add("docx_path", "block", docx["error"])
        else:
            docx["exists"] = docx["is_file"] = True
            docx["name"] = src_p.name
            docx["book_guess"] = src_p.stem
            try:
                docx["bytes"] = src_p.stat().st_size
            except OSError:
                pass
            if src_p.suffix.lower() != ".docx":
                docx["error"] = "不是 .docx 文件：%s" % src_p.name
                add("docx_path", "block", docx["error"])
            else:
                try:
                    src = read_docx_source(src_p)
                    docx["chapters"] = list(src.get("chapters") or [])
                    docx["paragraph_count"] = int(src.get("paragraph_count") or 0)
                    docx["chars"] = int(src.get("chars") or 0)
                except Exception as e:                      # noqa: BLE001
                    docx["error"] = "这份 Word 读不了：%s" % e
                    add("docx_path", "block", docx["error"])

    # ---- 模板目录
    tp = {"path": "", "given": bool(t_raw),
          "from_default": bool(not raw["template_dir"] and t_raw),
          "exists": False, "is_dir": False, "count": 0, "templates": [],
          "bad": [], "error": ""}
    if t_raw:
        tdir = Path(t_raw).expanduser()
        tp["path"] = str(tdir.resolve()) if tdir.exists() else str(tdir)
        if not tdir.exists():
            tp["error"] = "模板目录不存在：%s" % tdir
            add("template_dir", "block", tp["error"])
        elif not tdir.is_dir():
            tp["error"] = "这不是一个目录：%s" % tdir
            add("template_dir", "block", tp["error"])
        else:
            tp["exists"] = tp["is_dir"] = True
            names = list_template_files(tdir)
            for name in names:
                item = {"name": name, "bytes": 0, "ok": True, "error": ""}
                try:
                    fp = _safe_template_rel(tdir, name)
                    item["bytes"] = fp.stat().st_size
                    parse_template(read_text(fp), name=name)
                except Exception as e:                      # noqa: BLE001
                    item["ok"] = False
                    item["error"] = str(e)[:160]
                    tp["bad"].append(name)
                tp["templates"].append(item)
            tp["count"] = len(names)
            if not names:
                tp["error"] = "模板目录里没有任何 .md 模板：%s" % tdir
                add("template_dir", "block", tp["error"])
            elif tp["bad"]:
                add("template_dir", "warn",
                    "有 %d 份模板解析不了：%s（清单里别选它，或先修模板）"
                    % (len(tp["bad"]), "、".join(tp["bad"][:5])))

    # ---- 知识库根目录
    vp = {"path": "", "given": bool(v_raw),
          "from_default": bool(not raw["vault"] and v_raw),
          "exists": False, "is_dir": False, "entries": 0,
          "canonical_dirs": list(defaults["canonical_dirs"]),
          "canonical_found": [], "canonical_missing": [],
          "exclude_dirs": list(defaults["exclude_dirs"]),
          "index_dir": defaults["index_dir"], "index_pages": 0,
          "error": ""}
    if v_raw:
        vdir = Path(v_raw).expanduser()
        vp["path"] = str(vdir.resolve()) if vdir.exists() else str(vdir)
        if not vdir.exists():
            vp["error"] = "知识库根目录不存在：%s" % vdir
            add("vault", "block", vp["error"])
        elif not vdir.is_dir():
            vp["error"] = "这不是一个目录：%s" % vdir
            add("vault", "block", vp["error"])
        else:
            vp["exists"] = vp["is_dir"] = True
            for d in vp["canonical_dirs"]:
                if (vdir / str(d)).is_dir():
                    vp["canonical_found"].append(d)
                else:
                    vp["canonical_missing"].append(d)
            try:
                vp["entries"] = sum(
                    1 for _ in _iter_vault_md(vdir, vp["canonical_dirs"], vp["exclude_dirs"]))
            except Exception as e:                          # noqa: BLE001
                add("vault", "warn", "扫描已有词条出错：%s" % e)
            if not vp["canonical_dirs"]:
                add("vault", "warn",
                    "本机未配置回写扫描目录（config/writeback.local.yaml 的 canonical_dirs）："
                    "已有词条会扫描整个知识库，模板与索引也会算进去")
            elif vp["canonical_missing"]:
                add("vault", "warn",
                    "本机配置的扫描目录在库里没找到：%s" % "、".join(vp["canonical_missing"]))
            if vp["index_dir"]:
                idx = vdir / str(vp["index_dir"])
                if idx.is_dir():
                    vp["index_pages"] = sum(
                        1 for p in idx.glob("*.md") if not p.name.startswith("."))

    # ---- 沙盒落点
    book = raw["book_name"] or docx["book_guess"]
    sb = {"subdir": sub_raw, "book": book, "book_dir": "", "sandbox_root": "",
          "exists": False, "error": "", "ready": False}
    if vp["exists"] and vp["is_dir"]:
        try:
            info = _resolve_sandbox(v_raw, sub_raw, book or "（书名）",
                                    defaults["canonical_dirs"])
            sb["subdir"] = info["subdir"]
            sb["book"] = info["book"]
            sb["book_dir"] = info["book_dir"]
            sb["sandbox_root"] = info["sandbox_root"]
            sb["exists"] = Path(info["sandbox_root"]).is_dir()
            sb["ready"] = True
        except Exception as e:                              # noqa: BLE001
            sb["error"] = str(e)
            add("sandbox_subdir", "block", "沙盒落点不可用：%s" % e)

    has_block = any(p["level"] == "block" for p in problems)
    return {
        "ok": True,
        "can_create": bool(raw["docx_path"] and tp["count"] and vp["exists"]
                           and sb["ready"] and not has_block),
        "suggested_book": docx["book_guess"],
        "defaults": dict(defaults, has_local_config=local_cfg.is_file(),
                         local_config_rel=CONFIG_LOCAL_REL),
        "docx": docx,
        "template_dir": tp,
        "vault": vp,
        "sandbox": sb,
        "problems": problems,
    }


def write_bytes_path(dest: Any, data: bytes) -> None:
    """原子写字节（先 .tmp 再 replace）；文件内容不经过文本编码。"""
    p = Path(dest)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(p)


def _backup_before_write(dest: Path, data: bytes) -> None:
    if dest.exists():
        try:
            old = dest.read_bytes()
            write_bytes_path(dest.with_name(dest.name + ".bak"), old)
        except OSError:
            pass
    write_bytes_path(dest, data)


# ---------------------------------------------------------------- 模型调用

def _load_prompt(root: Any, name: str, variables: Dict[str, Any]) -> str:
    p = Path(str(root or ".")).resolve() / "prompts" / name
    if not p.is_file():
        raise WritebackError("提示词文件缺失：prompts/%s" % name)
    text = _norm_text(read_text(p))
    m = re.match(r"^---\s*\n.*?\n---\s*\n", text, re.S)
    body = text[m.end():] if m else text
    for k, v in (variables or {}).items():
        body = body.replace("{{" + k + "}}", str(v))
    return body


def _extract_json(text: str) -> Any:
    raw = str(text or "").strip()
    if not raw:
        raise WritebackError("模型输出是空的")
    fence = re.search(r"```(?:json)?\s*\n(.*?)\n```", raw, re.S)
    if fence:
        raw = fence.group(1).strip()
    try:
        return json.loads(raw)
    except Exception:  # noqa: BLE001
        pass
    start = raw.find("{")
    end = raw.rfind("}")
    if start >= 0 and end > start:
        try:
            return json.loads(raw[start:end + 1])
        except Exception:  # noqa: BLE001
            pass
    raise WritebackError("模型输出不是有效 JSON（前 120 字：%s）" % raw[:120])


def _ensure_client(root: Any, client: Any = None) -> Any:
    if client is not None:
        return client
    from utils.config_io import load_config_yaml
    from utils.llm_client import make_client
    cfg_path = Path(str(root or ".")).resolve() / "config" / "system.yaml"
    cfg = load_config_yaml(str(cfg_path)) or {}
    return make_client(cfg, "default")


def _record_usage(m: Dict[str, Any], result: Dict[str, Any]) -> None:
    # 2026-12-31：放行可以并发跑多条；并行的 _run_task 共用 batch 账本，计数必须串行。
    with _USAGE_LOCK:
        u = m.setdefault("model_usage", {"calls": 0, "tokens_in": 0, "tokens_out": 0})
        u["calls"] = int(u.get("calls") or 0) + 1
        u["tokens_in"] = int(u.get("tokens_in") or 0) + int(result.get("tokens") or 0)
        u["tokens_out"] = int(u.get("tokens_out") or 0) + int(result.get("tokens_out") or 0)
        if result.get("estimated"):
            u["estimated"] = True
        if result.get("model"):
            u["model"] = str(result.get("model"))
        if result.get("provider"):
            u["provider"] = str(result.get("provider"))


def _run_task(root: Any, client: Any, task_dir: Path, name: str, prompt: str,
              out_path: Path, batch: Dict[str, Any]) -> Any:
    """写任务书 → 跑模型 → 读 JSON 产物。失败抛 WritebackError（不留半截状态）。"""
    try:
        out_path.unlink(missing_ok=True)
    except OSError:
        pass
    task_file = client.write_task(task_dir, name, prompt)
    result = client.run_task(task_file) or {}
    _record_usage(batch, result)
    if result.get("exit_code"):
        detail = str(result.get("error") or result.get("stderr_tail")
                     or result.get("stdout_tail") or "").strip()
        raise WritebackError("模型调用失败（exit=%s）：%s"
                             % (result.get("exit_code"), detail[:300]))
    if not out_path.is_file():
        raise WritebackError("模型没有把结果写到指定文件：%s（%s）"
                             % (out_path.name,
                                str(result.get("stdout_tail") or "")[:160]))
    try:
        text = read_text(out_path)
    except Exception as e:  # noqa: BLE001
        raise WritebackError("模型结果文件读不了：%s" % e)
    return _extract_json(text)


# ---------------------------------------------------------------- 清单（创建批次）

def _parse_list_result(data: Any) -> List[Dict[str, Any]]:
    if isinstance(data, dict):
        items = data.get("items")
    else:
        items = data
    if not isinstance(items, list):
        raise WritebackError("模型给的清单不是 items 列表")
    out = []
    for it in items:
        if not isinstance(it, dict):
            continue
        name = _one_line(it.get("name"))
        if not name:
            continue
        out.append(it)
    return out


def _normalize_action(raw: Any) -> str:
    s = str(raw or "").strip().lower()
    if s in ("new", "新建", "新建词条"):
        return "new"
    if s in ("supplement", "supplement_existing", "补充", "补充已有", "补充已有词条"):
        return "supplement"
    if s in ("skip", "不建", "不建立"):
        return "skip"
    return "skip"


def create_batch(root: Any, docx_path: str, template_dir: str, book_name: str = "",
                 vault: str = "", sandbox_subdir: str = "",
                 client: Any = None) -> Dict[str, Any]:
    """起一个新批次：快照源 Word → 模型出候选清单 → 落 manifest（草稿数 = 0）。"""
    root_p = Path(str(root or ".")).resolve()
    cfg_defaults = load_defaults(root_p)
    template_dir = str(template_dir or "").strip() or cfg_defaults["template_dir"]
    vault = str(vault or "").strip() or cfg_defaults["vault"]
    sandbox_subdir = str(sandbox_subdir or "").strip() or cfg_defaults["sandbox_subdir"]
    canonical_dirs = list(cfg_defaults["canonical_dirs"])
    exclude_dirs = list(cfg_defaults["exclude_dirs"])
    index_dir = cfg_defaults["index_dir"]
    tdir = Path(str(template_dir or "")).expanduser()
    if not str(template_dir or "").strip() or not tdir.is_dir():
        raise TemplateError("模板目录不存在：%s" % (template_dir or "（空）"))
    templates = list_template_files(tdir)
    if not templates:
        raise TemplateError("模板目录里没有任何 .md 模板：%s" % tdir)
    src = Path(str(docx_path or "")).expanduser()
    if not str(docx_path or "").strip() or not src.is_file():
        raise WritebackError("成品 Word 不存在：%s" % (docx_path or "（空）"))
    book = _one_line(book_name) or src.stem
    # 这次能力必须落库内沙盒，所以创建时就要求库路径可用 —— 否则清单放行了也写不进去。
    sandbox_info = _resolve_sandbox(vault, sandbox_subdir, book, canonical_dirs)
    try:
        source_bytes = src.read_bytes()
    except OSError as e:
        raise WritebackError("源 Word 读不了（可能被占用）：%s" % e)
    source = read_docx_source(src)
    sha = hashlib.sha256(source_bytes).hexdigest()

    batch_id = _new_batch_id()
    bdir = _batch_dir(root_p, batch_id)
    try:
        bdir.mkdir(parents=True, exist_ok=False)
        write_bytes_path(bdir / "source.docx", source_bytes)
        tasks_dir = bdir / "tasks"
        tasks_dir.mkdir(parents=True, exist_ok=True)
        out_path = tasks_dir / "list_result.json"
        entries = scan_vault_entries(sandbox_info["vault"], canonical_dirs=canonical_dirs,
                                     exclude_dirs=exclude_dirs)
        vault_lines = []
        for e in entries[:400]:
            alias = ("（别名：%s）" % "、".join(e["aliases"])) if e.get("aliases") else ""
            vault_lines.append("- %s%s" % (e["path"], alias))
        batch: Dict[str, Any] = {
            "batch_id": batch_id,
            "created_at": _now(),
            "updated_at": _now(),
            "book": book,
            "source": {"path": str(src.resolve()), "snapshot": "source.docx",
                       "sha256": sha, "chars": source["chars"],
                       "paragraphs": source["paragraph_count"],
                       "chapters": source["chapters"][:200]},
            "template_dir": str(tdir.resolve()),
            "vault": sandbox_info["vault"],
            "sandbox_subdir": sandbox_info["subdir"],
            "sandbox_book_dir": sandbox_info["book_dir"],
            "canonical_dirs": canonical_dirs,
            "exclude_dirs": exclude_dirs,
            "index_dir": index_dir,
            "released": False,
            "released_at": "",
            "items": [],
            "revisions": [],
            "model_usage": {"calls": 0, "tokens_in": 0, "tokens_out": 0},
            "history": [{"at": _now(), "event": "created", "note": "起批并生成候选清单"}],
        }
        prompt = _load_prompt(root_p, "writeback_list.md", {
            "book_name": book,
            "template_dir": str(tdir.resolve()),
            "templates": "\n".join("- " + t for t in templates),
            "vault_entries": "\n".join(vault_lines) or "（库里没有已有词条）",
            "source_text": render_source_for_model(source),
            "path_output": str(out_path),
        })
        cl = _ensure_client(root_p, client)
        data = _run_task(root_p, cl, tasks_dir, "writeback_list_%s.md" % batch_id,
                         prompt, out_path, batch)
        raw_items = _parse_list_result(data)
        if not raw_items:
            raise WritebackError("模型没有给出任何候选词条")
        used_names = set()
        items: List[Dict[str, Any]] = []
        seq = 0
        for raw in raw_items:
            name = _one_line(raw.get("name"))
            key = _norm_name(name)
            if not name or key in used_names:
                continue
            used_names.add(key)
            seq += 1
            category = _one_line(raw.get("category")) or "其他"
            action = _normalize_action(raw.get("action"))
            basis, dropped = validate_basis(source, raw.get("basis"))
            lib = lookup_library(entries, name)
            model_action = action
            note = ""
            if action != "skip":
                if lib["exists"] and action == "new":
                    action = "supplement"
                    note = "库里已有同名词条，改为补充"
                elif not lib["exists"] and action == "supplement":
                    action = "new"
                    note = "库里没有同名词条，改为新建"
            tpl = _one_line(raw.get("template"))
            if tpl and tpl not in templates:
                tpl = suggest_template(category, templates, name, raw.get("reason") or "")
            if not tpl:
                tpl = suggest_template(category, templates, name, raw.get("reason") or "")
            item = {
                "id": "i%03d" % seq,
                "kind": {"new": "entry", "supplement": "supplement",
                         "skip": "skip"}.get(action, "entry"),
                "name": name,
                "category": category,
                "decision": action,
                "model_decision": model_action,
                "reason": _one_line(raw.get("reason"), "")[:400],
                "basis": basis,
                "basis_dropped": dropped,
                "library": {"exists": bool(lib.get("exists")),
                            "path": lib.get("path") or "",
                            "aliases": lib.get("aliases") or [],
                            "title": lib.get("title") or ""},
                "template": tpl,
                "template_sha256": "",
                "status": STATUS_SKIPPED if action == "skip" else STATUS_PENDING,
                "reject_reason": "",
                "draft_rel": "",
                "draft_sha256": "",
                "draft_chars": 0,
                "recheck": None,
                "diff_rel": "",
                "sandbox_path": "",
                "note": note,
                "updated_at": _now(),
                "history": [],
            }
            items.append(item)
        batch["items"] = items
        _save_manifest(root_p, batch)
        return batch
    except Exception:
        # 起批失败不留半截批次（零草稿、零沙盒写入）
        try:
            shutil.rmtree(bdir, ignore_errors=True)
        except Exception:  # noqa: BLE001
            pass
        try:
            wbroot = _wb_root(root_p)
            if wbroot.is_dir() and not any(wbroot.iterdir()):
                wbroot.rmdir()
        except OSError:
            pass
        raise


# ---------------------------------------------------------------- 清单编辑

def save_list(root: Any, batch_id: str, changes: List[Dict[str, Any]]) -> Dict[str, Any]:
    """用户在清单里改条目 / 档位 / 模板列。放行后不再允许改清单。"""
    m = _load_manifest(root, batch_id)
    if m.get("released"):
        raise WritebackError("清单已经放行过了；要改清单请新建一个批次")
    templates = list_template_files(m.get("template_dir") or "")
    entries = scan_vault_entries(m.get("vault") or "",
                                 canonical_dirs=m.get("canonical_dirs"),
                                 exclude_dirs=m.get("exclude_dirs"))
    by_id = {it["id"]: it for it in m.get("items", [])}
    for ch in changes or []:
        if not isinstance(ch, dict):
            continue
        iid = str(ch.get("id") or "")
        it = by_id.get(iid)
        if not it:
            raise WritebackError("清单里没有这一条：%s" % iid)
        if "decision" in ch:
            dec = _normalize_action(ch.get("decision"))
            lib = lookup_library(entries, it.get("name") or "")
            if dec == "supplement" and not lib["exists"]:
                raise WritebackError("“%s”在库里没有现成词条，不能改成“补充已有”" % it["name"])
            it["decision"] = dec
            it["kind"] = {"new": "entry", "supplement": "supplement",
                          "skip": "skip"}[dec]
            it["library"] = {"exists": bool(lib.get("exists")), "path": lib.get("path") or "",
                             "aliases": lib.get("aliases") or [],
                             "title": lib.get("title") or ""}
            it["status"] = STATUS_SKIPPED if dec == "skip" else (
                STATUS_PENDING if not it.get("draft_rel") else it.get("status") or STATUS_PENDING)
        if "template" in ch:
            tpl = _one_line(ch.get("template"))
            if tpl and tpl not in templates:
                raise WritebackError("模板目录里没有这个模板：%s" % tpl)
            it["template"] = tpl
            it["template_sha256"] = ""
        if "name" in ch:
            nm = _one_line(ch.get("name"))
            if not nm:
                raise WritebackError("词条名不能为空")
            it["name"] = nm
            lib = lookup_library(entries, nm)
            it["library"] = {"exists": bool(lib.get("exists")), "path": lib.get("path") or "",
                             "aliases": lib.get("aliases") or [],
                             "title": lib.get("title") or ""}
        if "category" in ch:
            it["category"] = _one_line(ch.get("category")) or "其他"
        if "reason" in ch:
            it["reason"] = _one_line(ch.get("reason"))[:400]
        it["updated_at"] = _now()
        it.setdefault("history", []).append({"at": _now(), "event": "list_edited"})
    m.setdefault("history", []).append({"at": _now(), "event": "list_saved",
                                        "note": "%d 条改动" % len(changes or [])})
    _save_manifest(root, m)
    return m


# ---------------------------------------------------------------- 放行 → 草稿

def _slot_lines_for_model(tpl: Dict[str, Any]) -> str:
    out = []
    for s in tpl["slots"]:
        hint = (s.get("hint") or "").replace("\n", " ⏎ ").strip()
        if len(hint) > 160:
            hint = hint[:160] + "…"
        out.append("- id=%s | kind=%s | label=%s | hint=%s"
                   % (s["id"], s["kind"], s.get("label") or "（无标题）", hint or "（空）"))
    return "\n".join(out)


def _excerpts_for_item(source: Dict[str, Any], item: Dict[str, Any],
                       max_chars: int = 7000) -> str:
    name = item.get("name") or ""
    basis_idx = set()
    for b in item.get("basis") or []:
        try:
            basis_idx.add(int(b.get("paragraph")))
        except (TypeError, ValueError):
            pass
    paras = source.get("paragraphs", [])
    by_idx = {p["index"]: p for p in paras}
    hit_idx = set(basis_idx)
    for p in paras:
        if name and name in p["text"]:
            hit_idx.add(p["index"])
    # 出处段落前后各带 1 段，便于理解语境
    expanded = set(hit_idx)
    ordered = [p["index"] for p in paras]
    for idx in hit_idx:
        if idx in by_idx:
            pos = ordered.index(idx)
            for nb in (pos - 1, pos + 1):
                if 0 <= nb < len(ordered):
                    expanded.add(ordered[nb])
    out = []
    total = 0
    for p in paras:
        if p["index"] not in expanded:
            continue
        line = "[章：%s｜段：%d] %s" % (p.get("chapter") or "卷首", p["index"], p["text"])
        if total + len(line) > max_chars:
            out.append("……（摘录到字数上限，剩余见清单依据与源快照）")
            break
        out.append(line)
        total += len(line)
    if not out:
        for p in paras[:12]:
            line = ("[章：%s｜段：%d] %s" % (p.get("chapter") or "卷首", p["index"],
                                          p["text"]))[:400]
            if total + len(line) > max_chars:
                break
            out.append(line)
            total += len(line)
    return "\n".join(out) or "（没有可用摘录）"


def _basis_for_model(item: Dict[str, Any]) -> str:
    out = []
    for b in item.get("basis") or []:
        out.append("- %s 第 %s 段：“%s”" % (b.get("chapter") or "", b.get("paragraph"),
                                          str(b.get("quote") or "")[:160]))
    return "\n".join(out) or "（没有有效依据；查不到的槽位写“（待补充）”）"


def _unified_diff(old_text: str, new_text: str, fromfile: str, tofile: str) -> str:
    old = _norm_text(old_text).splitlines(keepends=False)
    new = _norm_text(new_text).splitlines(keepends=False)
    diff = difflib.unified_diff(old, new, fromfile=fromfile, tofile=tofile, lineterm="")
    out = list(diff)
    if not out:
        return "（与现库词条无差异）\n"
    return "\n".join(out) + "\n"


def _diff_summary(diff_text: str) -> Dict[str, int]:
    added = sum(1 for ln in diff_text.splitlines() if ln.startswith("+") and not ln.startswith("+++"))
    removed = sum(1 for ln in diff_text.splitlines() if ln.startswith("-") and not ln.startswith("---"))
    return {"added_lines": added, "removed_lines": removed}


def release_batch(root: Any, batch_id: str, client: Any = None) -> Dict[str, Any]:
    """用户点“放行”：按清单里的模板生成草稿。失败时零草稿、清单不变。"""
    root_p = Path(str(root or ".")).resolve()
    m = _load_manifest(root_p, batch_id)
    if m.get("released"):
        raise WritebackError("这个批次已经放行过了")
    bdir = _batch_dir(root_p, batch_id)
    templates = list_template_files(m.get("template_dir") or "")
    if not templates:
        raise TemplateError("模板目录里没有任何 .md 模板：%s" % (m.get("template_dir") or ""))
    source = read_docx_source(bdir / (m.get("source") or {}).get("snapshot", "source.docx"))
    sandbox_info = _resolve_sandbox(m.get("vault") or "", m.get("sandbox_subdir") or "",
                                    m.get("book") or "未命名", m.get("canonical_dirs"))
    todo = [it for it in m.get("items", [])
            if it.get("decision") in ("new", "supplement")]
    if not todo:
        raise WritebackError("清单里没有任何“新建 / 补充已有”的条目 —— 没东西可写")
    # 先全部校验模板与库内词条（任一不过 → 零草稿、零覆盖）
    prepared: List[Tuple[Dict[str, Any], Dict[str, Any], str, str]] = []
    for it in todo:
        tname = it.get("template") or ""
        if not tname or tname not in templates:
            raise TemplateError("“%s”没选模板（或模板不在模板目录里）" % it.get("name"))
        tpl, tsha = load_template(m.get("template_dir"), tname)
        old_text = ""
        if it.get("decision") == "supplement":
            lib = it.get("library") or {}
            if not lib.get("exists") or not lib.get("path"):
                raise WritebackError("“%s”是补充已有词条，但库里找不到现成词条" % it.get("name"))
            try:
                page = read_vault_page(sandbox_info["vault"], lib["path"],
                                       canonical_dirs=m.get("canonical_dirs"))
            except WritebackError as e:
                raise WritebackError("“%s”的现库词条读不了：%s" % (it.get("name"), e))
            old_text = page.get("content") or ""
        prepared.append((it, tpl, tsha, old_text))

    cl = _ensure_client(root_p, client)
    tasks_dir = bdir / "tasks"
    tasks_dir.mkdir(parents=True, exist_ok=True)
    started_at = _now()
    total = len(prepared)
    try:
        workers = int(os.environ.get("NF_WRITEBACK_RELEASE_WORKERS", "4") or 4)
    except (TypeError, ValueError):
        workers = 4
    workers = max(1, min(workers, total))
    lock = threading.Lock()
    done_drafts: Dict[int, Dict[str, Any]] = {}
    active: Dict[int, str] = {}

    def _progress() -> None:
        _write_release_progress(bdir, {
            "active": True, "total": total, "done": len(done_drafts),
            "current": "、".join(active[k] for k in sorted(active))[:200],
            "workers": workers, "started_at": started_at,
        })

    def _fill_one(idx: int, item_tuple: Tuple[Dict[str, Any], Dict[str, Any], str, str]) -> Dict[str, Any]:
        it, tpl, tsha, old_text = item_tuple
        with lock:
            active[idx] = it.get("name") or it.get("id") or ""
            _progress()
        out_path = tasks_dir / ("%s_fill_result.json" % it["id"])
        existing_text = old_text if old_text else "（本次是新建词条，库里没有现成词条）"
        if existing_text and len(existing_text) > 9000:
            existing_text = existing_text[:9000] + "\n……（现库词条过长，已截断）"
        prompt = _load_prompt(root_p, "writeback_fill.md", {
            "book_name": m.get("book") or "",
            "name": it.get("name") or "",
            "category": it.get("category") or "其他",
            "action_label": ACTION_LABELS.get(it.get("decision") or "", ""),
            "template_name": it.get("template") or "",
            "template_sha256": tsha,
            "existing_entry": existing_text,
            "excerpts": _excerpts_for_item(source, it),
            "basis": _basis_for_model(it),
            "slots": _slot_lines_for_model(tpl),
            "path_output": str(out_path),
        })
        data = _run_task(root_p, cl, tasks_dir,
                         "writeback_fill_%s_%s.md" % (batch_id, it["id"]),
                         prompt, out_path, m)
        if isinstance(data, dict):
            values = data.get("slots") if isinstance(data.get("slots"), dict) else data
        else:
            raise WritebackError("“%s”的模型结果不是 {slots:{...}}" % it.get("name"))
        values = {str(k): ("" if v is None else str(v)) for k, v in (values or {}).items()}
        # 只认模板里真实存在的槽位 id，防止模型造字段
        allowed_ids = {s["id"] for s in tpl["slots"]}
        values = {k: v for k, v in values.items() if k in allowed_ids}
        errs = validate_slot_values(tpl, values)
        if errs:
            raise WritebackError("“%s”的槽位值不合法：%s"
                                 % (it.get("name"), "；".join(errs[:3])))
        draft_text = render_with_values(tpl, values)
        check = recheck(draft_text, tpl)
        if not check["ok"]:
            raise WritebackError("“%s”的结构回检没过：%s"
                                 % (it.get("name"), "；".join(check["errors"][:3])))
        return {
            "item": it, "tpl": tpl, "tsha": tsha, "text": draft_text,
            "values": values, "old_text": old_text, "check": check,
        }

    _write_release_progress(bdir, {
        "active": True, "total": total, "done": 0,
        "current": "", "workers": workers, "started_at": started_at,
    })
    try:
        errors: List[BaseException] = []
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(_fill_one, i, tup): i for i, tup in enumerate(prepared)}
            for fut in as_completed(futures):
                idx = futures[fut]
                try:
                    d = fut.result()
                except BaseException as e:              # noqa: BLE001
                    with lock:
                        active.pop(idx, None)
                        _progress()
                    errors.append(e)
                    continue
                with lock:
                    done_drafts[idx] = d
                    active.pop(idx, None)
                    _progress()
        if errors:
            raise errors[0]
        drafts = [done_drafts[i] for i in range(total)]
        # 全部成功才写草稿（原子性：前面任何一步失败 → 零草稿）
        draft_dir = bdir / "drafts"
        diff_dir = bdir / "diffs"
        draft_dir.mkdir(parents=True, exist_ok=True)
        diff_dir.mkdir(parents=True, exist_ok=True)
        for d in drafts:
            it = d["item"]
            rel = "drafts/%s_%s.md" % (it["id"], _safe_name(it["name"]))
            write_text(bdir / rel, d["text"])
            it["draft_rel"] = rel
            it["draft_sha256"] = sha256_text(d["text"])
            it["draft_chars"] = len(d["text"])
            it["template_sha256"] = d["tsha"]
            it["recheck"] = {"ok": True, "errors": []}
            it["status"] = STATUS_PENDING
            it["reject_reason"] = ""
            it["updated_at"] = _now()
            if it.get("decision") == "supplement":
                diff_rel = "diffs/%s.diff" % it["id"]
                diff_text = _unified_diff(d["old_text"], d["text"],
                                          fromfile="现库词条：" + (it.get("library") or {}).get("path", ""),
                                          tofile="补充稿：" + it.get("name", ""))
                write_text(bdir / diff_rel, diff_text)
                it["diff_rel"] = diff_rel
                it["diff_summary"] = _diff_summary(diff_text)
            it.setdefault("history", []).append({"at": _now(), "event": "draft_generated"})
        m["released"] = True
        m["released_at"] = _now()
        m.setdefault("history", []).append({"at": _now(), "event": "released",
                                           "note": "%d 条草稿" % len(drafts)})
        _save_manifest(root_p, m)
        _release_progress_path(bdir).unlink(missing_ok=True)
        return m
    except Exception:
        # 放行失败：清掉本轮可能写出的草稿 / 差异引用，清单保持“未放行”
        for it in m.get("items", []):
            if it.get("draft_rel"):
                try:
                    (bdir / it["draft_rel"]).unlink(missing_ok=True)
                except OSError:
                    pass
            if it.get("diff_rel"):
                try:
                    (bdir / it["diff_rel"]).unlink(missing_ok=True)
                except OSError:
                    pass
            it["draft_rel"] = ""
            it["diff_rel"] = ""
            it["draft_sha256"] = ""
            it["recheck"] = None
            if it.get("decision") in ("new", "supplement"):
                it["status"] = STATUS_PENDING
        m["released"] = False
        m["released_at"] = ""
        try:
            _save_manifest(root_p, m)
        except Exception:  # noqa: BLE001
            pass
        _release_progress_path(bdir).unlink(missing_ok=True)
        raise


# ---------------------------------------------------------------- 草稿与状态

def _item_by_id(m: Dict[str, Any], item_id: str) -> Dict[str, Any]:
    for it in m.get("items", []):
        if it.get("id") == item_id:
            return it
    for it in m.get("revisions", []):
        if it.get("id") == item_id:
            return it
    raise WritebackError("这个批次里没有条目：%s" % item_id)


def _refresh_draft_state(bdir: Path, m: Dict[str, Any]) -> bool:
    """重算草稿 sha256；内容（或模板）变了就把已审状态退回待审。"""
    changed = False
    tpl_dir = m.get("template_dir") or ""
    for it in m.get("items", []):
        if it.get("kind") not in ("entry", "supplement") or not it.get("draft_rel"):
            continue
        p = bdir / it["draft_rel"]
        if not p.is_file():
            continue
        sha = sha256_file(p)
        if sha != it.get("draft_sha256"):
            it["draft_sha256"] = sha
            it["draft_chars"] = len(read_text(p))
            if it.get("status") in (STATUS_APPROVED, STATUS_REJECTED):
                it["status"] = STATUS_PENDING
                it["reject_reason"] = ""
                it.setdefault("history", []).append(
                    {"at": _now(), "event": "auto_pending",
                     "note": "草稿内容变了（sha256 变），自动退回待审"})
            if tpl_dir and it.get("template"):
                try:
                    tpl, _ = load_template(tpl_dir, it["template"])
                    it["recheck"] = recheck(read_text(p), tpl)
                except TemplateError as e:
                    it["recheck"] = {"ok": False, "errors": [str(e)]}
            changed = True
        if it.get("template_sha256") and tpl_dir and it.get("template"):
            try:
                _, tsha = load_template(tpl_dir, it["template"])
                if tsha != it.get("template_sha256"):
                    it["template_changed"] = True
            except TemplateError as e:
                it["template_changed"] = True
                it["template_error"] = str(e)
    return changed


def get_batch(root: Any, batch_id: str) -> Dict[str, Any]:
    m = _load_manifest(root, batch_id)
    bdir = _batch_dir(root, batch_id)
    changed = _refresh_draft_state(bdir, m)
    if changed:
        _save_manifest(root, m)
    return m


def state(root: Any, batch_id: str = "") -> Dict[str, Any]:
    root_p = Path(str(root or ".")).resolve()
    wb = _wb_root(root_p)
    batches = []
    if wb.is_dir():
        for d in sorted(wb.iterdir(), reverse=True):
            if not d.is_dir() or not BATCH_ID_RE.match(d.name):
                continue
            try:
                m = get_batch(root_p, d.name)
            except WritebackError:
                continue
            items = m.get("items", [])
            batches.append({
                "batch_id": m["batch_id"], "book": m.get("book"),
                "created_at": m.get("created_at"), "updated_at": m.get("updated_at"),
                "released": bool(m.get("released")),
                "source_sha256": (m.get("source") or {}).get("sha256", ""),
                "chars": (m.get("source") or {}).get("chars", 0),
                "counts": {
                    "total": len(items),
                    "new": sum(1 for x in items if x.get("decision") == "new"),
                    "supplement": sum(1 for x in items if x.get("decision") == "supplement"),
                    "skip": sum(1 for x in items if x.get("decision") == "skip"),
                    "pending": sum(1 for x in items if x.get("status") == STATUS_PENDING),
                    "approved": sum(1 for x in items if x.get("status") == STATUS_APPROVED),
                    "rejected": sum(1 for x in items if x.get("status") == STATUS_REJECTED),
                },
                "model_usage": m.get("model_usage") or {},
            })
    current = None
    if batch_id:
        current = batch_view(root_p, batch_id)
    elif batches:
        current = batch_view(root_p, batches[0]["batch_id"])
    return {"ok": True, "batches": batches, "batch": current}


def _read_draft(root: Any, m: Dict[str, Any], item: Dict[str, Any]) -> str:
    bdir = _batch_dir(root, m["batch_id"])
    rel = item.get("draft_rel")
    if not rel:
        return ""
    p = bdir / rel
    if not p.is_file():
        return ""
    return read_text(p)


def batch_view(root: Any, batch_id: str) -> Dict[str, Any]:
    """给界面的批次视图：manifest + 草稿正文 + 差异正文（不含库全文）。"""
    m = get_batch(root, batch_id)
    bdir = _batch_dir(root, batch_id)
    out = dict(m)
    view_items = []
    for it in m.get("items", []):
        d = dict(it)
        d["draft_text"] = _read_draft(root, m, it)
        d["diff_text"] = ""
        if it.get("diff_rel") and (bdir / it["diff_rel"]).is_file():
            d["diff_text"] = read_text(bdir / it["diff_rel"])
        view_items.append(d)
    out["items"] = view_items
    out["revisions"] = list(m.get("revisions", []))
    out["template_names"] = list_template_files(m.get("template_dir") or "")
    out["release_progress"] = _read_release_progress(bdir)
    return out


def save_draft(root: Any, batch_id: str, item_id: str, text: str) -> Dict[str, Any]:
    """界面里手改草稿。先过结构回检；过了才写；sha256 变 → 回待审。"""
    root_p = Path(str(root or ".")).resolve()
    m = _load_manifest(root_p, batch_id)
    if not m.get("released"):
        raise WritebackError("清单还没放行，草稿不能改")
    it = _item_by_id(m, item_id)
    if it.get("kind") not in ("entry", "supplement"):
        raise WritebackError("只有词条草稿能改；修订建议请重新添加")
    if not it.get("draft_rel"):
        raise WritebackError("这一条还没有草稿（清单里是不是“不建”？）")
    tpl_dir = m.get("template_dir") or ""
    tpl, tsha = load_template(tpl_dir, it.get("template") or "")
    if it.get("template_sha256") and tsha != it["template_sha256"]:
        raise TemplateError("模板文件 sha256 变了（原 %s… → 新 %s…），请重新生成或核对模板"
                            % (it["template_sha256"][:12], tsha[:12]))
    new_text = _norm_text(text)
    if not new_text.strip():
        raise WritebackError("草稿不能是空的")
    check = recheck(new_text, tpl)
    if not check["ok"]:
        raise WritebackError("结构回检没过，没保存：" + "；".join(check["errors"][:4]))
    bdir = _batch_dir(root_p, batch_id)
    old_sha = it.get("draft_sha256") or ""
    write_text(bdir / it["draft_rel"], new_text)
    new_sha = sha256_text(new_text)
    it["draft_sha256"] = new_sha
    it["draft_chars"] = len(new_text)
    it["recheck"] = {"ok": True, "errors": []}
    if new_sha != old_sha:
        was = it.get("status")
        if was in (STATUS_APPROVED, STATUS_REJECTED):
            it["status"] = STATUS_PENDING
            it["reject_reason"] = ""
        it.setdefault("history", []).append(
            {"at": _now(), "event": "draft_edited",
             "note": ("已通过/已驳回 → 回待审（sha256 变）"
                      if was in (STATUS_APPROVED, STATUS_REJECTED) else "草稿已改")})
        if it.get("decision") == "supplement":
            old_page = ""
            lib = it.get("library") or {}
            try:
                old_page = read_vault_page(m.get("vault") or "", lib.get("path") or "",
                                           canonical_dirs=m.get("canonical_dirs")).get("content", "")
            except WritebackError:
                old_page = ""
            diff_rel = it.get("diff_rel") or ("diffs/%s.diff" % it["id"])
            diff_text = _unified_diff(old_page, new_text,
                                      fromfile="现库词条：" + (lib.get("path") or ""),
                                      tofile="补充稿：" + (it.get("name") or ""))
            write_text(bdir / diff_rel, diff_text)
            it["diff_rel"] = diff_rel
            it["diff_summary"] = _diff_summary(diff_text)
    it["updated_at"] = _now()
    m.setdefault("history", []).append({"at": _now(), "event": "draft_saved",
                                        "note": "%s（%s）" % (it["name"], item_id)})
    _save_manifest(root_p, m)
    return {"ok": True, "item": it, "draft_text": new_text,
            "status": it["status"], "status_label": STATUS_LABELS.get(it["status"], it["status"])}


# ---------------------------------------------------------------- 修订建议

def add_revision(root: Any, batch_id: str, target_file: str, before: str, after: str,
                 reason: str, source: str, name: str = "") -> Dict[str, Any]:
    """加一条修订建议（文件 / 改前 / 改后 / 理由 / 出处 五项必填）。"""
    root_p = Path(str(root or ".")).resolve()
    m = _load_manifest(root_p, batch_id)
    target = _one_line(target_file)
    before_s = _norm_text(before).strip("\n")
    after_s = _norm_text(after).strip("\n")
    reason_s = _one_line(reason)
    source_s = _one_line(source)
    missing = []
    if not target:
        missing.append("文件")
    if not before_s.strip():
        missing.append("改前")
    if not after_s.strip():
        missing.append("改后")
    if not reason_s:
        missing.append("理由")
    if not source_s:
        missing.append("出处")
    if missing:
        raise WritebackError("修订建议缺项：" + "、".join(missing))
    vp = Path(str(m.get("vault") or ""))
    if vp.is_dir():
        rel = target.replace("\\", "/")
        if rel.startswith("/") or (len(rel) > 1 and rel[1] == ":") or ".." in rel.split("/"):
            raise WritebackError("目标文件必须在库内：%s" % target)
        try:
            read_vault_page(vp, rel, canonical_dirs=m.get("canonical_dirs"))
            target_exists = True
        except WritebackError:
            target_exists = False
    else:
        target_exists = False
    revs = m.setdefault("revisions", [])
    rid = "r%03d" % (len(revs) + 1)
    item = {
        "id": rid, "kind": "revision", "decision": "revision",
        "name": _one_line(name) or ("修订：" + Path(target).name),
        "category": "修订建议",
        "target_file": target,
        "target_exists": target_exists,
        "before": before_s,
        "after": after_s,
        "reason": reason_s,
        "source": source_s,
        "status": STATUS_PENDING,
        "reject_reason": "",
        "sandbox_path": "",
        "diff_rel": "",
        "draft_rel": "",
        "draft_sha256": "",
        "updated_at": _now(),
        "history": [{"at": _now(), "event": "revision_added"}],
    }
    revs.append(item)
    m.setdefault("history", []).append({"at": _now(), "event": "revision_added",
                                        "note": "%s → %s" % (rid, target)})
    _save_manifest(root_p, m)
    return item


# ---------------------------------------------------------------- 审核 / 落沙盒

def _write_sandbox_file(book_dir: Path, rel: str, text: str) -> Path:
    rel_norm = rel.replace("\\", "/")
    if rel_norm.startswith("/") or ".." in rel_norm.split("/"):
        raise WritebackError("沙盒路径非法：%s" % rel)
    dest = (book_dir / rel_norm).resolve()
    try:
        dest.relative_to(book_dir.resolve())
    except ValueError:
        raise WritebackError("沙盒路径越界：%s" % rel)
    data = _norm_text(text).encode("utf-8")
    _backup_before_write(dest, data)
    return dest


def _render_list_md(m: Dict[str, Any]) -> str:
    lines = ["# 成品回写清单 · %s" % (m.get("book") or ""), "",
             "- 批次：%s" % m.get("batch_id"),
             "- 源 Word：%s" % (m.get("source") or {}).get("path", ""),
             "- 源快照 sha256：%s" % (m.get("source") or {}).get("sha256", ""),
             "- 生成时间：%s" % _now(),
             "- 库：%s" % m.get("vault", ""),
             "- 沙盒：%s" % (m.get("sandbox_book_dir") or ""),
             "- 模板目录：%s" % m.get("template_dir", ""), "",
             "## 已通过（落沙盒）", ""]
    approved = [x for x in m.get("items", []) if x.get("status") == STATUS_APPROVED]
    if not approved:
        lines.append("- （还没有已通过的词条）")
    for it in approved:
        lines += ["### %s（%s）" % (it.get("name"), ACTION_LABELS.get(it.get("decision"), it.get("decision"))),
                  "",
                  "- 模板：%s" % (it.get("template") or "（无）"),
                  "- 模板 sha256：%s" % (it.get("template_sha256") or ""),
                  "- 草稿 sha256：%s" % (it.get("draft_sha256") or ""),
                  "- 落点：%s" % (it.get("sandbox_path") or ""),
                  "- 依据："]
        if it.get("basis"):
            for b in it["basis"]:
                lines.append("    - %s 第 %s 段：“%s”" % (b.get("chapter"), b.get("paragraph"),
                                                       b.get("quote")))
        else:
            lines.append("    - （没有有效依据）")
        lines.append("")
    rejected = [x for x in m.get("items", []) if x.get("status") == STATUS_REJECTED]
    lines += ["## 已驳回（未落沙盒）", ""]
    if not rejected:
        lines.append("- （没有已驳回的条目）")
    for it in rejected:
        lines.append("- %s：%s" % (it.get("name"), it.get("reject_reason") or "（未填理由）"))
    revs = m.get("revisions", [])
    if revs:
        lines += ["", "## 修订建议", ""]
        for rv in revs:
            lines.append("- [%s] %s → %s：%s（%s）"
                         % (STATUS_LABELS.get(rv.get("status"), rv.get("status")),
                            rv.get("id"), rv.get("target_file"), rv.get("reason"),
                            rv.get("source")))
    return "\n".join(lines).rstrip() + "\n"


def _write_book_listing(m: Dict[str, Any], sandbox_info: Dict[str, str]) -> None:
    book_dir = Path(sandbox_info["book_dir"])
    book_dir.mkdir(parents=True, exist_ok=True)
    _write_sandbox_file(book_dir, "清单.md", _render_list_md(m))
    payload = {
        "book": m.get("book"),
        "batch_id": m.get("batch_id"),
        "source": m.get("source"),
        "template_dir": m.get("template_dir"),
        "vault": m.get("vault"),
        "generated_at": _now(),
        "items": [
            {k: it.get(k) for k in ("id", "name", "decision", "category", "status",
                                    "reject_reason", "template", "template_sha256",
                                    "draft_sha256", "sandbox_path", "basis", "reason")}
            for it in m.get("items", []) if it.get("status") in (STATUS_APPROVED, STATUS_REJECTED)
        ],
        "revisions": [
            {k: rv.get(k) for k in ("id", "target_file", "before", "after", "reason",
                                    "source", "status", "sandbox_path")}
            for rv in m.get("revisions", []) if rv.get("status") in (STATUS_APPROVED, STATUS_REJECTED)
        ],
    }
    _write_sandbox_file(book_dir, "清单.json",
                        json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def _revision_markdown(rv: Dict[str, Any]) -> str:
    return "\n".join([
        "# 修订建议：%s" % rv.get("target_file"),
        "",
        "- 文件：%s" % rv.get("target_file"),
        "- 理由：%s" % rv.get("reason"),
        "- 出处：%s" % rv.get("source"),
        "- 建议时间：%s" % rv.get("updated_at"),
        "",
        "## 改前",
        "",
        rv.get("before") or "",
        "",
        "## 改后",
        "",
        rv.get("after") or "",
        "",
    ])


def review_item(root: Any, batch_id: str, item_id: str, action: str, note: str = "") -> Dict[str, Any]:
    """审核一条：approve 通过（落沙盒）/ reject 驳回（留理由）/ reset 退回待审。

    通过 / 驳回只改状态与沙盒产物；绝不改草稿、绝不写正典。
    """
    root_p = Path(str(root or ".")).resolve()
    action = str(action or "").strip().lower()
    if action not in ("approve", "reject", "reset"):
        raise WritebackError("审核动作只能是 approve / reject / reset")
    m = get_batch(root_p, batch_id)          # 先刷新 sha256（变了自动回待审）
    bdir = _batch_dir(root_p, batch_id)
    is_rev = False
    it = None
    for x in m.get("items", []):
        if x.get("id") == item_id:
            it = x
            break
    if it is None:
        for x in m.get("revisions", []):
            if x.get("id") == item_id:
                it = x
                is_rev = True
                break
    if it is None:
        raise WritebackError("这个批次里没有条目：%s" % item_id)
    if it.get("status") == STATUS_SKIPPED:
        raise WritebackError("这一条在清单里是“不建”，没有可审的草稿")

    if action == "reject":
        reason = _one_line(note)
        if not reason:
            raise WritebackError("驳回必须写理由")
        it["status"] = STATUS_REJECTED
        it["reject_reason"] = reason
        it["updated_at"] = _now()
        it.setdefault("history", []).append({"at": _now(), "event": "rejected", "note": reason})
        if not is_rev:
            sandbox_info = _resolve_sandbox(m.get("vault") or "", m.get("sandbox_subdir") or "",
                                            m.get("book") or "未命名", m.get("canonical_dirs"))
            if Path(sandbox_info["book_dir"]).is_dir():
                _write_book_listing(m, sandbox_info)
        m.setdefault("history", []).append({"at": _now(), "event": "rejected",
                                            "note": "%s：%s" % (it.get("name"), reason)})
        _save_manifest(root_p, m)
        return {"ok": True, "item": it, "status": it["status"],
                "status_label": STATUS_LABELS.get(it["status"], it["status"]),
                "message": "已驳回：" + str(it.get("name"))}

    if action == "reset":
        it["status"] = STATUS_PENDING
        it["reject_reason"] = ""
        it["updated_at"] = _now()
        it.setdefault("history", []).append({"at": _now(), "event": "reset"})
        m.setdefault("history", []).append({"at": _now(), "event": "reset",
                                            "note": str(it.get("name"))})
        _save_manifest(root_p, m)
        return {"ok": True, "item": it, "status": it["status"],
                "status_label": STATUS_LABELS.get(it["status"], it["status"]),
                "message": "已退回待审：" + str(it.get("name"))}

    # ---- approve ----
    sandbox_info = _resolve_sandbox(m.get("vault") or "", m.get("sandbox_subdir") or "",
                                    m.get("book") or "未命名", m.get("canonical_dirs"))
    book_dir = Path(sandbox_info["book_dir"])
    if is_rev:
        missing = [label for k, label in (("target_file", "文件"), ("before", "改前"),
                                          ("after", "改后"), ("reason", "理由"),
                                          ("source", "出处")) if not str(it.get(k) or "").strip()]
        if missing:
            raise WritebackError("修订建议缺项，不能通过：" + "、".join(missing))
        rel = "修订建议/%s_%s.md" % (it.get("id"), _safe_name(Path(str(it.get("target_file"))).stem))
        dest = _write_sandbox_file(book_dir, rel, _revision_markdown(it))
        it["sandbox_path"] = rel
        it["status"] = STATUS_APPROVED
        it["reject_reason"] = ""
        it["updated_at"] = _now()
        it.setdefault("history", []).append({"at": _now(), "event": "approved"})
        _write_book_listing(m, sandbox_info)
        m.setdefault("history", []).append({"at": _now(), "event": "approved",
                                            "note": "%s（修订建议）" % it.get("name")})
        _save_manifest(root_p, m)
        return {"ok": True, "item": it, "status": it["status"],
                "status_label": STATUS_LABELS.get(it["status"], it["status"]),
                "sandbox_path": rel, "sandbox_file": str(dest),
                "message": "已通过，落沙盒：" + rel}

    if not m.get("released"):
        raise WritebackError("清单还没放行：没有草稿可审")
    if not it.get("draft_rel"):
        raise WritebackError("这一条没有草稿")
    draft_path = bdir / it["draft_rel"]
    if not draft_path.is_file():
        raise WritebackError("草稿文件不在了：%s" % it["draft_rel"])
    # 模板 sha 必须与起草时一致；模板变了就不让通过（防旧审核给新模板背书）
    tpl, tsha = load_template(m.get("template_dir") or "", it.get("template") or "")
    if it.get("template_sha256") and tsha != it["template_sha256"]:
        raise TemplateError("模板文件 sha256 变了（原 %s… → 新 %s…）：不能按旧回检放行，请重新生成草稿"
                            % (it["template_sha256"][:12], tsha[:12]))
    draft_text = read_text(draft_path)
    check = recheck(draft_text, tpl)
    if not check["ok"]:
        it["recheck"] = {"ok": False, "errors": check["errors"]}
        it["status"] = STATUS_PENDING
        it["updated_at"] = _now()
        _save_manifest(root_p, m)
        raise WritebackError("结构回检没过，不能通过：" + "；".join(check["errors"][:4]))
    it["recheck"] = {"ok": True, "errors": []}
    if it.get("decision") == "supplement":
        rel = "补充稿/%s.md" % _safe_name(it.get("name"))
        rel_diff = "补充稿/%s.diff.md" % _safe_name(it.get("name"))
    else:
        rel = "词条/%s.md" % _safe_name(it.get("name"))
        rel_diff = ""
    dest = _write_sandbox_file(book_dir, rel, draft_text)
    if rel_diff:
        diff_rel = it.get("diff_rel")
        diff_text = ""
        if diff_rel and (bdir / diff_rel).is_file():
            diff_text = read_text(bdir / diff_rel)
        else:
            lib = it.get("library") or {}
            old_page = ""
            try:
                old_page = read_vault_page(sandbox_info["vault"], lib.get("path") or "",
                                           canonical_dirs=m.get("canonical_dirs")).get("content", "")
            except WritebackError:
                old_page = ""
            diff_text = _unified_diff(old_page, draft_text,
                                      fromfile="现库词条：" + (lib.get("path") or ""),
                                      tofile="补充稿：" + (it.get("name") or ""))
        _write_sandbox_file(book_dir, rel_diff,
                            "# 补充稿与现库词条差异 · %s\n\n```diff\n%s```\n"
                            % (it.get("name"), diff_text if diff_text.endswith("\n")
                               else diff_text + "\n"))
        it["sandbox_diff_path"] = rel_diff
    it["sandbox_path"] = rel
    it["status"] = STATUS_APPROVED
    it["reject_reason"] = ""
    it["updated_at"] = _now()
    it.setdefault("history", []).append({"at": _now(), "event": "approved",
                                        "note": "落沙盒：" + rel})
    _write_book_listing(m, sandbox_info)
    m.setdefault("history", []).append({"at": _now(), "event": "approved",
                                        "note": "%s → %s" % (it.get("name"), rel)})
    _save_manifest(root_p, m)
    return {"ok": True, "item": it, "status": it["status"],
            "status_label": STATUS_LABELS.get(it["status"], it["status"]),
            "sandbox_path": rel, "sandbox_file": str(dest),
            "message": "已通过，落沙盒：" + rel}


def queue_view(root: Any, batch_id: str) -> Dict[str, Any]:
    """三栏审稿页要的完整视图：批次 + 草稿 + diff + 每条的结构回检状态。"""
    v = batch_view(root, batch_id)
    items = []
    for it in v.get("items", []):
        if it.get("decision") == "skip":
            continue
        items.append(it)
    for rv in v.get("revisions", []):
        items.append(rv)
    return {"batch": {k: v.get(k) for k in ("batch_id", "book", "released", "released_at",
                                            "source", "template_dir", "vault", "sandbox_book_dir",
                                            "model_usage", "created_at", "updated_at")},
            "items": items}


# ---------------------------------------------------------------- 只读辅助（HTTP 域用）

def vault_reference(root: Any, batch_id: str, item_id: str = "") -> Dict[str, Any]:
    m = get_batch(root, batch_id)
    vault = m.get("vault") or ""
    it: Dict[str, Any] = {}
    if item_id:
        for x in list(m.get("items", [])) + list(m.get("revisions", [])):
            if x.get("id") == item_id:
                it = x
                break
    ctx = vault_context(vault, it or {},
                        canonical_dirs=m.get("canonical_dirs"),
                        exclude_dirs=m.get("exclude_dirs"),
                        index_dir=m.get("index_dir") or "")
    ctx["ok"] = True
    return ctx


def vault_search(root: Any, batch_id: str, q: str) -> Dict[str, Any]:
    m = get_batch(root, batch_id)
    ex = list(m.get("exclude_dirs") or [])
    if m.get("sandbox_subdir"):
        ex.append(str(m.get("sandbox_subdir")))
    return {"ok": True, "query": q,
            "results": search_vault(m.get("vault") or "", q, exclude_dirs=ex,
                                    canonical_dirs=m.get("canonical_dirs"))}


def vault_page(root: Any, batch_id: str, rel_path: str) -> Dict[str, Any]:
    m = get_batch(root, batch_id)
    page = read_vault_page(m.get("vault") or "", rel_path,
                           canonical_dirs=m.get("canonical_dirs"))
    return {"ok": True, **page}


def vault_resolve(root: Any, batch_id: str, target: str) -> Dict[str, Any]:
    m = get_batch(root, batch_id)
    vault = m.get("vault") or ""
    hit = resolve_vault_target(vault, target, canonical_dirs=m.get("canonical_dirs"),
                               exclude_dirs=m.get("exclude_dirs"))
    if not hit:
        return {"ok": False, "error": "库里没有这一页：" + target}
    page = read_vault_page(vault, hit["path"], canonical_dirs=m.get("canonical_dirs"))
    return {"ok": True, **page}
