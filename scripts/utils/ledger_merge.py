# -*- coding: utf-8 -*-
"""四账合并注入（2026-12-22，问卷 `critique-ledger-20261222` S2=A）。

四本账**并存**，但进 prompt 前先合并且去重，同一 claim / quote 只出现一次：

| 账 | 文件 | 谁写 |
|---|---|---|
| 讨论约束 | `data/discuss/` | `utils.discussion` |
| 已定决策 | `data/canon/` | `utils.canon`（由调用方作为 canon_text 传入） |
| 批评账 | `data/critique/nodes.jsonl` | `utils.critique_map` |
| 驳回账 | `data/rejects/dislikes.jsonl` | `utils.dislike_ledger` |

**冲突不静默**：同一句话在一个来源是已定、另一个来源是已否时，不进任何普通段落，
而是进最后的“冲突，待作者裁定”段，两边都列出来。与 canon 文本冲突时同样显式列出；
与已定决策完全相同的 accepted 条目视为重复，只保留 canon 那一份。

预算：返回块的字符数**不超过** `max_chars`（尾部“另有 N 条”也受预算约束）。
"""
from __future__ import annotations

import re
from pathlib import Path

#: 三类进入注入的状态（superseded 归 rejected 展示，tag 区分）
BUCKETS = ("accepted", "rejected", "open")


def _norm(text):
    return "".join(re.findall(r"[A-Za-z0-9\u4e00-\u9fff]+", str(text or "")))


def _clip(text, n):
    s = " ".join(str(text or "").split())
    return s if len(s) <= n else s[:n] + "…"


def current_book_name(root="."):
    """当前书书名（写账时打 anchor.book，注入时只认这本书）。读不到返回空串。"""
    try:
        from utils.project_config import load_project_yaml
        p = Path(root) / "config" / "project.yaml"
        if not p.exists():
            return ""
        proj = load_project_yaml(p) or {}
        return str((proj.get("book") or {}).get("name") or "").strip()
    except Exception:                                          # noqa: BLE001
        return ""


def _discussion_entries(chapter, root):
    try:
        from utils import discussion as D
        cons = D.load_constraints(chapter, root=root)
    except Exception as e:                                     # noqa: BLE001
        print("[ledger_merge] WARN 讨论约束读取失败（本块不带讨论账）："
              "%s: %s" % (type(e).__name__, str(e)[:120]))
        return []
    out = []
    for key, label in D.DIMENSIONS:
        for item in cons.get(key) or []:
            text = str(item or "").strip()
            if not text:
                continue
            rejected = (key == "must_not")
            out.append({
                "source": "discussion", "src_label": "讨论结论",
                "bucket": "rejected" if rejected else "accepted",
                "tag": label if not rejected else "绝不发生",
                "text": text, "reason": "", "quote": "", "anchor": {},
            })
    return out


def _critique_entries(root, book=None):
    try:
        from utils import critique_map as CM
        rows = CM.prompt_entries(root, book=book)
    except Exception as e:                                     # noqa: BLE001
        print("[ledger_merge] WARN 批评账读取失败（本块不带批评账）："
              "%s: %s" % (type(e).__name__, str(e)[:120]))
        return []
    out = []
    for row in rows:
        kind = row.get("kind")
        a = row.get("anchor") or {}
        if kind == "rejected":
            bucket, tag = "rejected", "已否"
        elif kind == "superseded":
            bucket, tag = "rejected", "已被取代"
        elif kind == "accepted":
            bucket, tag = "accepted", "已定"
        else:
            bucket, tag = "open", "待讨论"
        out.append({
            "source": "critique", "src_label": "批评账",
            "bucket": bucket, "tag": tag,
            "text": str(row.get("text") or "").strip(),
            "reason": str(row.get("reason") or "").strip(),
            "quote": str(a.get("quote") or "").strip(),
            "anchor": a, "id": row.get("id") or "",
            "depth": row.get("depth") or "",
        })
    return out


def _dislike_entries(root):
    try:
        from utils import dislike_ledger as DL
        rows, _broken = DL.load(root)
    except Exception as e:                                     # noqa: BLE001
        print("[ledger_merge] WARN 驳回账读取失败（本块不带驳回账）："
              "%s: %s" % (type(e).__name__, str(e)[:120]))
        return []
    out = []
    for e in rows:
        text = str(e.get("claim") or "").strip()
        if not text:
            continue
        out.append({
            "source": "dislike", "src_label": "驳回账",
            "bucket": "rejected",
            "tag": DL.KIND_LABELS.get(e.get("kind"), "已否"),
            "text": text, "reason": str(e.get("reason") or "").strip(),
            "quote": "", "anchor": {"chapter": e.get("chapter")},
            "id": e.get("id") or "",
        })
    return out


def collect_entries(root=".", chapter=None, book=None, *, include_discussion=True,
                    include_critique=True, include_dislike=True):
    """按来源顺序收集四账条目（canon 由调用方以文本传入，不在这里解析）。"""
    out = []
    if include_discussion:
        out.extend(_discussion_entries(chapter, root))
    if include_critique:
        out.extend(_critique_entries(root, book))
    if include_dislike:
        out.extend(_dislike_entries(root))
    return out


def _keys(entry):
    keys = []
    t = _norm(entry.get("text"))
    if t:
        keys.append(("text", t))
    q = _norm(entry.get("quote"))
    if q:
        keys.append(("quote", q))
    return keys


def merge_entries(entries, canon_text=""):
    """去重 + 冲突检测。返回 `(kept, conflicts)`。

    - 同 bucket 的同一 claim/quote：只留第一条（后条的 reason 补进前条）；
    - 不同 bucket（如一个已定一个已否）：两边都不进普通段，进 `conflicts`；
    - 与 `canon_text` 相撞：accepted 视为重复丢弃；rejected/open 视为冲突。
    """
    kept, conflicts, index = [], [], {}

    def _drop(e):
        if e in kept:
            kept.remove(e)
        for k in e.get("_keys", []):
            if index.get(k) is e:
                del index[k]

    for raw in entries or []:
        e = dict(raw)
        if not _norm(e.get("text")):
            continue
        e["_keys"] = _keys(e)
        matched = []
        for k in e["_keys"]:
            hit = index.get(k)
            if hit is not None and hit is not e and hit not in matched:
                matched.append(hit)
        if not matched:
            kept.append(e)
            for k in e["_keys"]:
                index[k] = e
            continue
        if any(m.get("bucket") != e.get("bucket") for m in matched):
            for m in matched:
                _drop(m)
                conflicts.append({"text": e.get("text") or m.get("text") or "",
                                  "why": "同一说法在两个来源里状态相反",
                                  "left": m, "right": e})
            continue
        for m in matched:
            if not m.get("reason") and e.get("reason"):
                m["reason"] = e.get("reason")
            if not m.get("quote") and e.get("quote"):
                m["quote"] = e.get("quote")
            srcs = list(m.get("sources") or [m.get("source")])
            if e.get("source") and e["source"] not in srcs:
                srcs.append(e["source"])
            m["sources"] = [x for x in srcs if x]

    if canon_text:
        cn = _norm(canon_text)
        filtered = []
        for e in kept:
            t = _norm(e.get("text"))
            q = _norm(e.get("quote"))
            hit = (len(t) >= 8 and t in cn) or (len(q) >= 8 and q in cn)
            if not hit:
                filtered.append(e)
                continue
            if e.get("bucket") == "accepted":
                continue
            conflicts.append({
                "text": e.get("text") or "",
                "why": "与已定决策冲突",
                "left": {"source": "canon", "src_label": "已定决策",
                         "bucket": "accepted", "tag": "已定",
                         "text": e.get("text") or ""},
                "right": e,
            })
        kept = filtered

    return kept, conflicts


def _render(kept, conflicts, canon_text=""):
    """把去重后的条目排成 markdown 段落（调用方已确认非空）。"""
    lines = [
        "## 写作约束与批评账（四账合并）",
        "",
        "以下是这本书已有的写作约束与批评。已否的不要再提，已定的必须守住，未结的才讨论。",
        "同一说法只出现一次；状态相反时列在“冲突”段，由作者裁定。",
    ]

    def section(title, rows, render):
        if not rows:
            return
        lines.append("")
        lines.append("### " + title)
        for e in rows:
            lines.append(render(e))

    section("⚠ 冲突，待作者裁定（不替你选）", conflicts,
            lambda c: "- “%s”：%s（左：%s %s / 右：%s %s）"
            % (_clip(c.get("text"), 60), c.get("why", "冲突"),
               c.get("left", {}).get("src_label") or c.get("left", {}).get("source") or "?",
               c.get("left", {}).get("tag") or "",
               c.get("right", {}).get("src_label") or c.get("right", {}).get("source") or "?",
               c.get("right", {}).get("tag") or ""))

    rejected = [e for e in kept if e.get("bucket") == "rejected"]
    accepted = [e for e in kept if e.get("bucket") == "accepted"]
    opens = [e for e in kept if e.get("bucket") == "open"]

    section("已否 / 绝不发生（不要再提，也不要换个说法重提）", rejected,
            lambda e: "- [%s] %s%s" % (
                e.get("tag") or "已否", _clip(e.get("text"), 80),
                (" —— 理由：" + _clip(e.get("reason"), 80)) if e.get("reason") else ""))

    section("已定 / 必须守住", accepted,
            lambda e: "- [%s] %s%s" % (
                e.get("tag") or "已定", _clip(e.get("text"), 90),
                (" —— 理由：" + _clip(e.get("reason"), 80)) if e.get("reason") else ""))

    section("未结、待讨论的问题", opens,
            lambda e: "- [%s] %s%s" % (
                {"root": "根基", "structure": "结构", "surface": "表层"}.get(
                    e.get("depth"), e.get("depth") or "问题"),
                _clip(e.get("text"), 80),
                (" —— " + e.get("source", "")) if e.get("source") else ""))
    return "\n".join(lines)


def build_block(root=".", chapter=None, *, book=None, canon_text="", max_chars=1200,
                include_discussion=True, include_critique=True, include_dislike=True):
    """生成一段不超过 max_chars 的合并注入块；四账都空时返回空串。"""
    try:
        limit = int(max_chars)
    except (TypeError, ValueError):
        limit = 1200
    if limit <= 0:
        return ""
    entries = collect_entries(root, chapter=chapter, book=book,
                              include_discussion=include_discussion,
                              include_critique=include_critique,
                              include_dislike=include_dislike)
    kept, conflicts = merge_entries(entries, canon_text=canon_text)
    if not kept and not conflicts:
        return ""
    lines = _render(kept, conflicts).split("\n")
    if len("\n".join(lines)) <= limit:
        return "\n".join(lines)

    # 超预算：保留头与冲突/已定/已否，最后按行裁剪并说明还有多少条没列。
    head = []
    body = []
    content_start = 0
    for i, ln in enumerate(lines):
        if ln.startswith("- "):
            content_start = i
            break
    head = lines[:content_start] if content_start else lines[:]
    body = lines[content_start:] if content_start else []
    out = list(head)
    used = len("\n".join(out))
    dropped = 0
    for ln in body:
        if used + len(ln) + 1 > limit - 100:
            dropped += 1
            continue
        out.append(ln)
        used += len(ln) + 1
    if dropped:
        note = "- ……另有 %d 条没列进来（预算 %d 字），见各账原文件" % (dropped, limit)
        while out and len("\n".join(out + [note])) > limit:
            last = out.pop()
            if last.startswith("- "):
                dropped += 1
            note = "- ……另有 %d 条没列进来（预算 %d 字），见各账原文件" % (dropped, limit)
        out.append(note)
    text = "\n".join(out)
    if len(text) > limit:
        text = text[:limit]
    return text
