# -*- coding: utf-8 -*-
"""禁忌句/垃圾句（OB35 终稿反馈 2026-12-19 用户注）—— 唯一词表 + 扫描 + 写作注入。

用户原话（摘要）：各种检查应该在给用户人工终审前全部自觉做完；并点名一批垃圾句，
说“这些全是全要删掉全要毙掉的东西……本来从一开始就不应该生成出来”。

本模块只查词面、只点名/拦截，不改正文。
专名纪律（S-15）：表里只放通用片语/句式，**不放任何真实素材专名**。
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Tuple

#: 逐字禁句（通用片语；出现即判失败）
_LITERALS: Tuple[str, ...] = (
    "一下一下，很稳",
    "像水渗进沙子里",
    "白线在他脚边亮了一下",
    "喉咙发紧",
    "手指在土里抠紧",
    "磨得发白",
    "像在念一份与自己无关的公文",
    "训练是从站桩开始的",
)

#: 同型句式（正则）；与上面同一批用户反馈
_PATTERNS: Tuple[Tuple[str, str], ...] = (
    ("声音很平，像在", r"声音很平[，,]?像在"),
)

_RULES: List[Tuple[str, re.Pattern]] = (
    [(p, re.compile(re.escape(p))) for p in _LITERALS]
    + [(label, re.compile(rx)) for label, rx in _PATTERNS]
)


def find_hits(text: str) -> List[Dict[str, Any]]:
    """返回命中的禁句 [{phrase, start, end}]，按位置排序；重叠只留先出现的最长那条。"""
    s = str(text or "")
    raw: List[Tuple[int, str]] = []
    for _label, rx in _RULES:
        for m in rx.finditer(s):
            if m.group(0):
                raw.append((m.start(), m.group(0)))
    raw.sort(key=lambda x: (x[0], -len(x[1])))
    out: List[Dict[str, Any]] = []
    for pos, phrase in raw:
        if out and pos < out[-1]["end"]:
            continue
        out.append({"phrase": phrase, "start": pos, "end": pos + len(phrase)})
    return out


def _line_no(text: str, pos: int) -> int:
    return text.count("\n", 0, pos) + 1


def issues(text: str, where: str = "", limit: int = 10) -> List[str]:
    """把命中变成可读问题（含第几行与命中片语）；where 如“第N章 / 合并稿”。"""
    hits = find_hits(text)
    if not hits:
        return []
    prefix = (str(where).strip() + "：") if str(where or "").strip() else ""
    out = ["%s禁忌句“%s”（第 %d 行）" % (prefix, h["phrase"], _line_no(text, h["start"]))
           for h in hits[:limit]]
    if len(hits) > limit:
        out.append("%s另有 %d 处禁忌句（先清理已列出的）" % (prefix, len(hits) - limit))
    return out


def prompt_block() -> str:
    """写进 stage4 任务书的禁句块（不改 prompts/**；失败由调用方兜底）。"""
    labels = list(_LITERALS) + [label for label, _ in _PATTERNS]
    lines = [
        "## 禁止套话（出现即判失败）",
        "下面这些套话/陈词滥调本书一律不许出现（逐字或换词写都不行）：",
    ]
    lines += ["- “%s”" % p for p in labels]
    lines.append("写法要求：不用这些现成句；换成具体动作、物件、感官细节。")
    return "\n".join(lines) + "\n"


__all__ = ["find_hits", "issues", "prompt_block"]
