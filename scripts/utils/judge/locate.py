# -*- coding: utf-8 -*-
"""结构指标的**定位与闭环**（2026-12-07，P1）。

## 要治的病

六项结构指标（J16–J21）现在只回答“这一章越线了 → 需人工抽样”，然后就没有下一步：
作者拿到“对话段占比偏低”，还得自己从头读一遍找出是哪几段。
**报警不收尾 = 没有闭环**，这正是文本质量那条卡里排第 1 的短板。

## 本模块只做两件确定的事

1. **定位**：把越线指标拆到**段级** —— 是哪几段造成的，给出段号 + 首句摘录。
2. **比较**：同一章改前/改后的指标对照，回答“这次改动到底改好了没有”。

## 三条纪律（照抄项目既有口径）

- **只给证据，不给结论**：不说“这段该删”，只说“这段贡献了 X”。
  哪一段该不该留是创作决策，归作者。
- **不适用就说 N/A**：无对白的散文体不报“对话段占比 0%”，那是误报。
- **改好没改好要能反向**：新增的“变差”也要报，不能只看是否收敛 ——
  只看收敛的话，把所有段删到只剩一句也能“通过”。

## 定位怎么算（每一项都说清依据）

| 指标 | 定位到哪 | 依据 |
|---|---|---|
| 对话段占比偏低 | **非对白段**（按字数降序） | 这些段就是拉低比例的分子 |
| 平均段长偏高 | **最长的几段** | 直接贡献该均值 |
| 格言式单句密度高 | **命中的那些整段** | 与 `measure` 同一判据（6–25 字、无逗号分号、句末标点） |
| 连续单回合问答长 | **最长那串问答的起止句** | 段号由对白所在段反查 |
| 问号占对白低 | **不含问号的对白句** | 抽样前 8 句，标段号 |
| 角色句长差小 | **每个说话人的平均句长** | 列出各人数字，让作者自己看是不是“一个腔” |

用法：
    python scripts/judge_structure.py --chapter 3 --locate      # CLI 由外层接
    from utils.judge.locate import locate_chapter, compare
"""
from __future__ import annotations

import re

from utils.judge.structure import (
    BY_CODE, MIN_SPEAKER_TURNS, QUOTE_CLOSE, QUOTE_OPEN,
    _char_count, _dialogue_sentences, measure, split_paragraphs,
)

#: 每类问题最多列几条（列全部会把界面淹掉，也不是“定位”而是重贴正文）
MAX_ITEMS = 8
#: 摘录长度（段首几个字）
SNIP = 40


def _snip(para, n=SNIP):
    s = re.sub(r"\s+", " ", (para or "")).strip()
    return s[:n] + ("…" if len(s) > n else "")


def _is_dialogue(para):
    return QUOTE_OPEN in para and QUOTE_CLOSE in para


def _aphorism(p):
    """与 `structure.measure` 的格言判据**逐字相同** —— 两处判据漂移就没人信了。"""
    from utils.judge.structure import APHORISM_MAX, APHORISM_MIN
    return (APHORISM_MIN <= _char_count(p) <= APHORISM_MAX
            and p.rstrip().endswith(("。", "！", "？"))
            and not re.search(r"[，,；;：:、]", p))


def _locate_question_ratio(paras):
    """问号占对白低 → 列出不含问号的对白句（带段号）。"""
    out = []
    for idx, para in enumerate(paras):
        if not _is_dialogue(para):
            continue
        for s in _dialogue_sentences(para):
            if not s.rstrip().endswith(("？", "?")):
                out.append({"para": idx + 1, "quote": _snip(s, 30)})
            if len(out) >= MAX_ITEMS:
                return out
    return out


def _locate_single_turn(paras, turns):
    """连续单回合问答长 → 找到最长那串，给出起止句与所在段。"""
    if not turns:
        return []
    best_end, best_len, cur = -1, 0, 0
    i = 0
    while i < len(turns) - 1:
        if turns[i]["q"] and not turns[i + 1]["q"]:
            cur += 1
            if cur > best_len:
                best_len, best_end = cur, i + 1
            i += 2
        else:
            cur = 0
            i += 1
    if best_len <= 0:
        return []
    start = best_end - best_len * 2 + 1
    span = turns[max(0, start):best_end + 1]
    return [{
        "pairs": best_len,
        "from_para": span[0].get("para") if span else None,
        "to_para": span[-1].get("para") if span else None,
        "sample": " / ".join(t.get("text", "")[:18] for t in span[:4]),
        "hint": "问答成对推进、没有插话与沉默 —— 把其中任意一轮改成“答非所问”或加一句动作",
    }]


def _locate_speaker_spread(turns):
    """角色句长差小 → 列出每个说话人的平均句长，让作者自己看。"""
    by = {}
    for t in turns:
        sp = t.get("speaker") or ""
        if sp:
            by.setdefault(sp, []).append(t.get("length") or 0)
    rows = [{"speaker": sp, "turns": len(v),
             "avg": round(sum(v) / len(v), 1)}
            for sp, v in by.items() if len(v) >= MIN_SPEAKER_TURNS]
    rows.sort(key=lambda r: -r["avg"])
    return rows


def _locate_aphorism(paras):
    out = [{"para": i + 1, "text": _snip(p, 26)}
           for i, p in enumerate(paras) if not _is_dialogue(p) and _aphorism(p)]
    return out[:MAX_ITEMS]


def _locate_dialogue_cover(paras):
    """对话段占比低 → 列出最长的几个**非对白段**（它们拉低了比例）。"""
    rows = []
    for i, p in enumerate(paras):
        if _is_dialogue(p):
            continue
        rows.append({"para": i + 1, "hanzi": _char_count(p), "text": _snip(p)})
    rows.sort(key=lambda r: -r["hanzi"])
    return rows[:MAX_ITEMS]


def _locate_avg_para_len(paras):
    rows = [{"para": i + 1, "hanzi": _char_count(p), "text": _snip(p)}
            for i, p in enumerate(paras)]
    rows.sort(key=lambda r: -r["hanzi"])
    return rows[:MAX_ITEMS]


#: 指标 → 定位函数。**每个函数都只读自己的证据，不猜“该不该改”。**
_LOCATORS = {
    "question_ratio": lambda paras, turns: _locate_question_ratio(paras),
    "single_turn_streak": lambda paras, turns: _locate_single_turn(paras, turns),
    "speaker_spread": lambda paras, turns: _locate_speaker_spread(turns),
    "aphorism_density": lambda paras, turns: _locate_aphorism(paras),
    "dialogue_cover": lambda paras, turns: _locate_dialogue_cover(paras),
    "avg_para_len": lambda paras, turns: _locate_avg_para_len(paras),
}


def _turns_with_para(paras):
    """把对白句摊平成 turns，并记住它来自第几段（定位要段号）。"""
    turns = []
    for idx, para in enumerate(paras):
        head = para.split(QUOTE_OPEN)[0] if QUOTE_OPEN in para else ""
        from utils.judge.structure import _speaker_in_head
        speaker = _speaker_in_head(head)
        for s in _dialogue_sentences(para):
            turns.append({
                "q": s.rstrip().endswith(("？", "?")),
                "speaker": speaker,
                "length": _char_count(s),
                "para": idx + 1,
                "text": s.strip(),
            })
    return turns


def locate_chapter(text, triggered):
    """把一章的越线项拆到段级。`triggered` 是 `structure.evaluate` 的输出。

    返回 `[{code, label, value, limit, direction, hint, items, rows?}]` ——
    `items` 是可定位的条目（可能为空：例如缺数据时如实空着，不编）。
    """
    paras = split_paragraphs(text)
    turns = _turns_with_para(paras)
    out = []
    for t in triggered or []:
        code = t.get("code")
        fn = _LOCATORS.get(code)
        items = fn(paras, turns) if fn else []
        d = BY_CODE.get(code) or {}
        out.append({
            "code": code,
            "label": t.get("label") or d.get("label"),
            "value": t.get("value"),
            "limit": t.get("limit"),
            "direction": t.get("direction") or d.get("direction"),
            "hint": t.get("hint") or d.get("hint"),
            "unit": d.get("unit"),
            "items": items,
            # 说话人那项给的是“每人的平均数”，字段名不同，界面上要分开画
            "items_kind": "speakers" if code == "speaker_spread" else "paragraphs",
        })
    return out


def compare(before, after):
    """同一章改前/改后：逐项给出变化方向。**双向都看**（变差也要报）。

    参数是两次 `structure.measure` 的返回值（`{code: 数值|None}`）。
    返回 `[{code,label,unit,direction,before,after,delta,verdict}]`，
    `verdict` ∈ improved / worse / same / unknown（任一侧缺数据 = unknown，不猜）。
    """
    rows = []
    for code, d in BY_CODE.items():
        b, a = (before or {}).get(code), (after or {}).get(code)
        name, unit, direction = d["label"], d["unit"], d["direction"]
        if b is None or a is None:
            rows.append({"code": code, "label": name, "unit": unit,
                         "direction": direction, "before": b, "after": a,
                         "delta": None, "verdict": "unknown"})
            continue
        delta = round(a - b, 4)
        # 方向：min 项越大越好；max 项越小越好
        if abs(delta) < (0.0005 if unit == "比例" else 0.05):
            verdict = "same"
        elif (delta > 0) == (direction == "min"):
            verdict = "improved"
        else:
            verdict = "worse"
        rows.append({"code": code, "label": name, "unit": unit,
                     "direction": direction, "before": b, "after": a,
                     "delta": delta, "verdict": verdict})
    return rows


def summary(before, after):
    """一句话结论：改好了几项 / 变差几项 / 没变几项。"""
    rows = compare(before, after)
    imp = [r["label"] for r in rows if r["verdict"] == "improved"]
    worse = [r["label"] for r in rows if r["verdict"] == "worse"]
    same = [r["label"] for r in rows if r["verdict"] == "same"]
    unknown = [r["label"] for r in rows if r["verdict"] == "unknown"]
    if not imp and not worse:
        text = "这一轮六项指标都没变化（改的是别的维度，或改得太小）。"
    elif worse and not imp:
        text = ("这一轮**只有变差**：%s —— 改动方向可能反了。" % "、".join(worse))
    elif worse:
        text = ("改好 %d 项（%s），但**同时变差** %d 项（%s）—— 别只看收敛，"
                "删到只剩一句也能让某些指标“变好”。"
                % (len(imp), "、".join(imp), len(worse), "、".join(worse)))
    else:
        text = "改好 %d 项：%s。" % (len(imp), "、".join(imp))
    return {"rows": rows, "improved": imp, "worse": worse,
            "same": same, "unknown": unknown, "text": text}


def measure_text(text):
    """薄封装：给外部（API / CLI）算一次指标，免得它们各自 import 内部函数。"""
    return measure(text)
