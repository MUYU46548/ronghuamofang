# -*- coding: utf-8 -*-
"""读者卡点推演（P2-2，2026-12-30）：按“读者会在哪一段停下来”排序。

## 边界（先说不做什么）

机器不知道读者真实在哪停。这里只把**可量证据**排个队：长段、连续无对白叙述、
冒号/数字密度、同一 6-gram 反复、重复整句 —— 然后给出**读者可能停下来的段落**，
每条带 `needs_confirm: true` 与 `risk_record`，由作者确认。

借 DKE v14 的小件（不搬事件日志内核）：
`DecisionPoint`（候选停点）+ `diff4` 四行差异（剧情 / 角色 / 伏笔账 / 代价）
+ `needs_confirm` + `risk_record`。排序按段落卡点分，不按错误条数。
零 token、确定性、不改正文。
"""
from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

from utils.prose_metrics import analyze, paragraphs
from utils.word_count import count_cn_words
from utils import anchor_guard

_QUOTE_RE = re.compile(r"[\u201c\u300c\u300e《\"]")


def _ngrams(text, n=6):
    cjk = re.sub(r"[^\u4e00-\u9fff]", "", text or "")
    return Counter(cjk[i:i + n] for i in range(max(0, len(cjk) - n + 1)))


def predict(text, chapter=None, top=8):
    """单章读者卡点推演（只报告，不改正文）。"""
    text = str(text or "")
    paras = paragraphs(text)
    if not paras:
        return {"ok": True, "active": False, "chapter": chapter,
                "reason": "正文为空（没有可推演的段落）", "decisions": []}
    body = "\n\n".join(paras)
    metrics = analyze(body)
    six = _ngrams(body, 6)
    repeated = [(g, c) for g, c in six.items() if c > 3]
    repeated.sort(key=lambda x: -x[1])
    paras_meta = []
    decisions = []
    for idx, p in enumerate(paras):
        p = p.strip()
        if not p:
            continue
        han = count_cn_words(p)
        reasons = []
        score = 0.0
        if han >= 120:
            add = min(3.0, 1.0 + (han - 120) / 80.0)
            score += add
            reasons.append("段落过长（%d 汉字）" % han)
        if not _QUOTE_RE.search(p) and han >= 80:
            score += 1.0
            reasons.append("无对白的长叙述")
            if idx >= 2 and all(
                    not _QUOTE_RE.search((paras[j] or "").strip() or "x")
                    and count_cn_words(paras[j]) >= 60 for j in (idx - 1, idx - 2)):
                score += 1.0
                reasons.append("连续三段以上无对白长叙述")
        colons = p.count("：") + p.count(":")
        digits = len(re.findall(r"\d[\d,]*", p))
        if colons >= 2:
            score += min(1.5, colons * 0.5)
            reasons.append("冒号 %d 个（像在解释/列举）" % colons)
        if digits >= 5:
            score += min(1.5, digits * 0.2)
            reasons.append("阿拉伯数字 %d 处（像在报数据）" % digits)
        for g, c in repeated:
            if g in re.sub(r"[^\u4e00-\u9fff]", "", p):
                score += min(2.0, 0.5 * c)
                reasons.append("模板 6-gram“%s”全书 %d 次出现在本段" % (g, c))
                break
        paras_meta.append({"index": idx, "hanzi": han, "score": score,
                           "reasons": reasons})
        if score > 0:
            level = "high" if score >= 3 else "medium"
            decisions.append({
                "chapter": chapter, "para_index": idx, "quote": p[:90],
                "score": round(score, 2), "reasons": reasons,
                "needs_confirm": True,
                "risk_record": {"level": level, "flags": reasons},
                "diff4": {
                    "剧情": "若读者在这里停下：本段（%d 汉字）的承诺/悬念是否马上有回报？" % han,
                    "角色": "本段的人物目标与行动是否看得见？" if not _QUOTE_RE.search(p)
                            else "对白是否推进了人物关系/信息？",
                    "伏笔账": "本段是否埋下或回收了伏笔？机器只按字面看到"
                              " %d 处长叙述/模板复读，需你确认。" % (
                                 1 if any("模板" in r for r in reasons) else 0),
                    "代价": "若删/改本段：可能丢掉 %d 汉字的信息或气氛；先确认它是否可被下一段替代。"
                            % han,
                },
            })
    decisions.sort(key=lambda d: (-d["score"], d["para_index"]))
    decisions = decisions[:max(1, int(top or 8))]
    total_para = len(paras)
    notes = ["按读者可能停下来的位置排序，不是按错误条数；所有条目都需要作者确认。"]
    if not decisions:
        notes.append("没有段落越过可量特征线 —— 这只是机器没看到，不等于好读。")
    return {
        "ok": True, "active": True, "chapter": chapter,
        "metrics": metrics,
        "paragraphs": total_para,
        "decisions": decisions,
        "template_6grams": [{"gram": g, "count": c} for g, c in repeated[:8]],
        "notes": notes,
        "rule": "只按可量证据排序；不改正文，不自动判好坏。",
    }


def predict_book(root=".", chapters=None, top=8):
    rootp = Path(root)
    if chapters:
        nums = [int(x) for x in chapters]
    else:
        found = set()
        for layer in ("refined", "checked", "raw"):
            d = rootp / "data" / "chapters" / layer
            if d.is_dir():
                found.update(int(p.stem) for p in d.glob("*.md")
                             if p.stem.isdigit())
        nums = sorted(found)
    rows = []
    for n in nums:
        text, layer = anchor_guard.chapter_text(rootp, n)
        r = predict(text, chapter=n, top=top)
        r["layer"] = layer
        rows.append(r)
    return {
        "ok": True,
        "chapters": rows,
        "count": sum(len(r.get("decisions") or []) for r in rows),
        "rule": "读者卡点：按段落停点分数排序，需作者确认。",
    }


def render(d):
    if not isinstance(d, dict):
        return "读者卡点：读不出"
    if "chapters" in d:
        lines = ["读者卡点推演（%d 章 / %d 个候选停点）"
                 % (len(d.get("chapters") or []), d.get("count", 0))]
        for ch in d.get("chapters") or []:
            lines.append("第 %s 章（%s）%d 个候选停点"
                         % (ch.get("chapter"), ch.get("layer") or "?", 
                            len(ch.get("decisions") or [])))
            for dec in ch.get("decisions") or []:
                lines.append("  第 %d 段（分 %.2f）：%s"
                             % (dec["para_index"] + 1, dec["score"],
                                "；".join(dec["reasons"])))
                lines.append("      %s" % dec["quote"])
        return "\n".join(lines)
    if not d.get("active"):
        return "读者卡点：%s" % (d.get("reason") or "未生效")
    lines = ["读者卡点推演：第 %s 章（%d 段 / %d 候选）"
             % (d.get("chapter"), d.get("paragraphs", 0),
                len(d.get("decisions") or []))]
    for dec in d.get("decisions") or []:
        lines.append("  第 %d 段（分 %.2f）：%s"
                     % (dec["para_index"] + 1, dec["score"],
                        "；".join(dec["reasons"])))
        lines.append("      " + dec["quote"])
    for n in d.get("notes") or []:
        lines.append("注：" + n)
    return "\n".join(lines)
