# -*- coding: utf-8 -*-
"""裁判源（authority）—— 第 6 维，**独立模块，不接现有流程**。

## 缺口来源（不是我造的需求）

`710/规划/墨坊缺口评估_20261209.md:74` 原文：

  > 这本书 80% 的返工是"同一件事三份说法，没有东西规定哪份算数"。
  > 顺序是：**已发表正文 > 设定词条 > 年表 > 本书旧稿**。
  > 这条已经在上一轮问卷里被写进 `discussion.py` 的缺口（第 6 维），但还没做。

`discussion.py:39` 的 DIMENSIONS 现在只有五维（must / must_not / voice /
foreshadow_plant / foreshadow_payoff），没有 authority。`discuss_ai.py:48`
的 EVIDENCE_KINDS 也只有 quote/setting/judge/outline，不带"谁算数"。

## 本模块只做一件事

给定两条**互相冲突的说法**，判哪条算数。纯函数：零 token、零 IO、零依赖、
不 import 讨论模块的任何东西。调用方自己决定要不要接（`discussion.py`
的第六维、`verify_payload`、界面都**不**因此改动）。

## 裁判源顺序（唯一真源，来自上面的评估文档）

  已发表正文  > 设定词条  > 年表  > 本书旧稿

映射到现有 EVIDENCE_KINDS：

  quote  → 已发表正文（逐字命中，最高）
  setting→ 设定词条
  judge  → 年表（时序/世界观裁定）
  outline→ 本书旧稿（草稿，最低）

## 诚实边界（不许假装能判）

1. **同级不判**：两条同 rank 的说法（如两条 setting）返回
   `verdict="tie"`，交作者定。不编一个"更可信"的理由。
2. **未知源不判**：不在映射里的 kind 返回 `verdict="unknown"`，
   不悄悄当最低级 —— 否则拼错一个词就把证据静默降级。
3. **真值未接**：本模块判的是"声明的源"，不验证 quote 是否真命中正文、
   不验证 setting 是否真在设定库。那是 `verify_payload` 的职责，
   本模块不碰。

用法：
  from utils.evidence_authority import rank_source, resolve
  rank_source("quote")            # -> (3, "已发表正文")
  resolve({"source": "setting", "text": "灰隼用前颈"},
          {"source": "outline", "text": "灰隼用后颈"})
  # -> {"verdict": "left", "winner": ..., "loser": ..., "reason": "..."}
"""
from __future__ import annotations

# 低 → 高。数字越大越算数。
SOURCE_RANK = {
    "outline": 0,     # 本书旧稿（草稿）
    "judge": 1,       # 年表
    "setting": 2,     # 设定词条
    "quote": 3,       # 已发表正文
}

SOURCE_LABEL = {
    "outline": "本书旧稿",
    "judge": "年表",
    "setting": "设定词条",
    "quote": "已发表正文",
}

# EVIDENCE_KINDS 的别名，让调用方传 kind 也能用（不引入依赖，字面量在此钉死）
_ALIAS = {
    "published": "quote",
    "canon": "quote",
    "timeline": "judge",
    "draft": "outline",
}


def normalize(source):
    """把源标识归一到 SOURCE_RANK 的键。归一化不了返回 None（不猜）。"""
    if source is None:
        return None
    s = str(source).strip().lower()
    if not s:
        return None
    s = _ALIAS.get(s, s)
    return s if s in SOURCE_RANK else None


def rank_source(source):
    """→ (rank:int, label:str)。未知源返回 (None, None)，不静默降级。"""
    key = normalize(source)
    if key is None:
        return None, None
    return SOURCE_RANK[key], SOURCE_LABEL[key]


def resolve(left, right):
    """裁两条冲突说法。left/right 是 dict，至少含 `source` 与 `text`。

    返回 dict：
      verdict = left | right | tie | unknown
      winner  = 胜出的那条原 dict（tie/unknown 时为 None）
      loser   = 落败的那条原 dict
      reason  = 人话，说清"为什么它算数"
    """
    left = left if isinstance(left, dict) else {}
    right = right if isinstance(right, dict) else {}
    lrank, llabel = rank_source(left.get("source"))
    rrank, rlabel = rank_source(right.get("source"))

    if lrank is None or rrank is None:
        bad = []
        if lrank is None:
            bad.append(repr(left.get("source")))
        if rrank is None:
            bad.append(repr(right.get("source")))
        return {"verdict": "unknown", "winner": None, "loser": None,
                "reason": "裁判源认不出：%s。不猜，交作者定。" % " / ".join(bad)}

    if lrank == rrank:
        return {"verdict": "tie", "winner": None, "loser": None,
                "reason": "两条同源（都是%s），本模块不判同级，交作者定。" % llabel}

    if lrank > rrank:
        win, lose, wr, lr = left, right, llabel, rlabel
        verdict = "left"
    else:
        win, lose, wr, lr = right, left, rlabel, llabel
        verdict = "right"

    return {"verdict": verdict, "winner": win, "loser": lose,
            "reason": "以%s为准（高于%s）：%s" % (wr, lr, str(win.get("text") or "").strip())}


def resolve_many(items):
    """多条里选最终算数的一条。同级并列返回 tie + 并列的下标，不硬选。"""
    parsed = []
    for i, it in enumerate(items or []):
        d = it if isinstance(it, dict) else {}
        r, label = rank_source(d.get("source"))
        parsed.append((r, i, it, label))

    unknown = [i for r, i, _, _ in parsed if r is None]
    if unknown:
        return {"verdict": "unknown", "winner": None, "index": None,
                "reason": "第 %s 条的源认不出，不猜。" % ", ".join(map(str, unknown))}
    if not parsed:
        return {"verdict": "tie", "winner": None, "index": None,
                "reason": "没有可比的说法。"}

    top = max(r for r, _, _, _ in parsed)
    tied = [i for r, i, _, _ in parsed if r == top]
    label = next(lbl for r, _, _, lbl in parsed if r == top)
    if len(tied) > 1:
        return {"verdict": "tie", "winner": None, "index": None,
                "reason": "有 %d 条同为%s，不判同级，交作者定。" % (len(tied), label)}
    idx = tied[0]
    return {"verdict": "picked", "winner": items[idx], "index": idx,
            "reason": "以%s为准（rank=%d）。" % (label, top)}
