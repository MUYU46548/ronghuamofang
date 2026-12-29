# -*- coding: utf-8 -*-
"""讨论引文核验报告（只读，2026-12-22）。

## 为什么

`discuss_ai.verify_evidence()` 的硬规则是：一轮里所有 `quote` 一条都命中不了原文
→ 整轮 `missing_quote` 不落盘（两道入口都同一份）。它是对的，但作者看不到“这一轮
逐条到底哪几条能对上、哪几条对不上”。本模块只**读**已落盘的 `.ai.json` 与当前
正文，给出一张逐条 `verified` 状态的报告：

- **不改** discuss_ai 的整轮丢弃行为；
- **不写** 任何文件（`.ai.json` / 讨论稿 / 正文都不动）；
- 只校验 `kind == quote`；setting / judge / outline 明示为 `not_applicable`；
- 报告里的 `verified` 是**按当前正文**重新算的（与 `verify_evidence` 同口径：
  去空白后包含；整句不中时用前 12 字；不跨章）；
- 同时保留 `stored_verified`（当时落盘的标记），两者不同就说明“正文后来变了”。
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional

from utils import discussion
from utils import discuss_ai
from utils.file_io import read_text


def _ai_path_for_md(md: Path) -> Path:
    return md.with_suffix(".ai.json")


def _scope_of_dir(name: str) -> Any:
    if name == "book":
        return "book"
    if name.isdigit():
        return int(name)
    return None


def _verify_quote(chapter: Any, quote: str, root: Path) -> Dict[str, Any]:
    """按 verify_evidence 的同一口径核一条 quote（不抛异常、不改行为）。"""
    if discussion.is_book_scope(chapter):
        try:
            from utils import discuss_context as _dc
            if _dc.book_draft_ready(root):
                return discuss_ai.verify_book_quote(quote, root)
        except Exception:                                      # noqa: BLE001
            pass
        return {"verified": None, "status": "not_applicable", "method": "none",
                "layer": "", "body_chars": 0, "reason": "书级讨论没有本章正文，quote 不适用"}
    body, layer = discuss_ai.chapter_body(chapter, root)
    nb = discuss_ai._norm(body)
    q = discuss_ai._norm(quote)
    if not nb:
        return {"verified": False, "status": "no_body", "method": "none",
                "layer": "", "body_chars": 0,
                "reason": "第 %s 章没有正文（读不到正文层）" % chapter}
    if not q:
        return {"verified": False, "status": "unverified", "method": "none",
                "layer": layer, "body_chars": len(body), "reason": "quote 为空"}
    if q in nb:
        return {"verified": True, "status": "matched", "method": "exact",
                "layer": layer, "body_chars": len(body), "reason": ""}
    if len(q) >= discuss_ai.QUOTE_FALLBACK_HEAD:
        head = q[:discuss_ai.QUOTE_FALLBACK_HEAD]
        if head in nb:
            return {"verified": True, "status": "matched", "method": "prefix12",
                    "layer": layer, "body_chars": len(body),
                    "reason": "整句没中，但前 %d 字命中（与 verify_evidence 同容错）"
                              % discuss_ai.QUOTE_FALLBACK_HEAD}
    return {"verified": False, "status": "unverified", "method": "none",
            "layer": layer, "body_chars": len(body),
            "reason": "在当前章正文里找不到这句（去空白后仍不命中）"}


def _verify_item(item: Any, chapter: Any, root: Path) -> Dict[str, Any]:
    if not isinstance(item, dict):
        return {"kind": "", "name": "", "quote": "", "why": "",
                "verified": None, "stored_verified": None,
                "status": "not_applicable", "method": "none",
                "reason": "evidence 条目不是对象，无法核验"}
    kind = str(item.get("kind") or "").strip().lower()
    quote = str(item.get("quote") or "")
    stored = item.get("verified")
    out = {
        "kind": kind,
        "name": str(item.get("name") or ""),
        "quote": quote,
        "why": str(item.get("why") or ""),
        "stored_verified": stored if isinstance(stored, bool) else None,
    }
    if kind != "quote":
        out.update({"verified": None, "status": "not_applicable", "method": "none",
                    "reason": "非 quote 类（%s），不比对正文" % (kind or "?")})
        return out
    res = _verify_quote(chapter, quote, root)
    out.update(res)
    if out.get("stored_verified") is not None and out["verified"] is not None:
        out["changed_since_turn"] = out["stored_verified"] != out["verified"]
    return out


def _thread(chapter: Any, md: Path, root: Path) -> Dict[str, Any]:
    ai_path = _ai_path_for_md(md)
    try:
        payload = json.loads(read_text(ai_path))
    except (OSError, ValueError):
        payload = None
    if not isinstance(payload, dict):
        return {"chapter": chapter, "topic": md.stem,
                "file": ai_path.relative_to(root).as_posix(),
                "has_payload": False, "evidence": [],
                "summary": {"total": 0, "quote": 0, "verified": 0, "unverified": 0,
                            "not_applicable": 0, "all_quotes_missed": False},
                "note": "有讨论稿，但还没有结构化 AI 轮产物（.ai.json）"}
    items = payload.get("evidence")
    verified_items = [_verify_item(it, chapter, root) for it in (items or [])]
    quote_items = [it for it in verified_items if it.get("kind") == "quote"]
    n_quote = len(quote_items)
    n_ok = sum(1 for it in quote_items if it.get("verified") is True)
    n_bad = sum(1 for it in quote_items if it.get("verified") is False)
    summary = {
        "total": len(verified_items),
        "quote": n_quote,
        "verified": n_ok,
        "unverified": n_bad,
        "not_applicable": len(verified_items) - n_quote,
        "all_quotes_missed": bool(n_quote and n_ok == 0),
    }
    return {
        "chapter": chapter,
        "topic": md.stem,
        "file": ai_path.relative_to(root).as_posix(),
        "has_payload": True,
        "round": payload.get("round"),
        "model": payload.get("model") or "",
        "at": payload.get("at") or "",
        "stance": payload.get("stance") or "",
        "evidence": verified_items,
        "stored_verify": payload.get("verify") if isinstance(payload.get("verify"), dict) else {},
        "summary": summary,
        "note": "",
    }


def build(root=".", chapter: Any = None, topic: Optional[str] = None) -> Dict[str, Any]:
    """只读扫描讨论目录，返回逐条核验报告 dict。

    - `chapter`：None 扫全部；int 扫某章；"book" 扫书级；
    - `topic`：按讨论文件名（slug）精确筛；不给扫全部。
    """
    rootp = Path(root).resolve()
    base = rootp / "data" / "discuss"
    threads = []
    notes = []
    if not base.is_dir():
        notes.append("没有 discussions 目录（%s）—— 不是‘没有引文问题’"
                     % base.relative_to(rootp).as_posix())
        return {"ok": True, "generated_at": datetime.now().isoformat(timespec="seconds"),
                "scope": {"chapter": chapter, "topic": topic},
                "threads": [], "notes": notes, "read_only": True}
    want_ch = None
    if chapter is not None:
        want_ch = "book" if discussion.is_book_scope(chapter) else int(chapter)
    for d in sorted(p for p in base.iterdir() if p.is_dir()):
        ch = _scope_of_dir(d.name)
        if ch is None:
            continue
        if want_ch is not None and ch != want_ch:
            continue
        for md in sorted(d.glob("*.md")):
            if md.name.endswith(".session.md"):
                continue
            if topic and md.stem != str(topic):
                continue
            threads.append(_thread(ch, md, rootp))
    return {
        "ok": True,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "scope": {"chapter": chapter, "topic": topic},
        "threads": threads,
        "notes": notes,
        "read_only": True,
        "behavior_note": "只读报告；不改讨论引文的硬规则（全失配仍整轮丢弃、不落盘）",
    }


def render_markdown(report: Dict[str, Any]) -> str:
    """人读版报告。"""
    lines = ["# 讨论引文核验报告（只读）", "",
             "> 只读：不改讨论稿、不改 .ai.json、不改正文；讨论轮的‘全失配整轮丢弃’规则不变。",
             "", "- 生成时间：%s" % report.get("generated_at", ""),
             "- 范围：%s / %s" % (report.get("scope", {}).get("chapter") or "全部章",
                                 report.get("scope", {}).get("topic") or "全部主题")]
    notes = report.get("notes") or []
    if notes:
        lines += ["- 备注：" + n for n in notes]
    threads = report.get("threads") or []
    if not threads:
        lines += ["", "（没有找到带结构化 AI 轮产物的讨论 — 不是通过）"]
        return "\n".join(lines) + "\n"
    for t in threads:
        lines += ["", "## %s · %s" % (("整本书" if t.get("chapter") == "book"
                                        else "第 %s 章" % t.get("chapter")),
                                       t.get("topic", "")),
                  "", "- 文件：`%s`" % t.get("file", ""),
                  "- 轮次：%s · 模型：%s · 时间：%s"
                  % (t.get("round") if t.get("round") is not None else "—",
                     t.get("model") or "—", t.get("at") or "—")]
        if t.get("note"):
            lines += ["- 说明：" + t["note"]]
        s = t.get("summary") or {}
        lines += ["- 小结：quote %d 条 · 当前命中 %d · 不命中 %d · 非引文 %d%s"
                  % (s.get("quote", 0), s.get("verified", 0), s.get("unverified", 0),
                     s.get("not_applicable", 0),
                     " · **全部失配**" if s.get("all_quotes_missed") else "")]
        ev = t.get("evidence") or []
        if ev:
            lines += ["", "| # | kind | verified | 状态 | 引文 | 说明 |",
                      "|---|---|---|---|---|---|"]
            for i, it in enumerate(ev, 1):
                q = str(it.get("quote") or "").replace("|", "\\|").replace("\n", " ")
                why = str(it.get("why") or "").replace("|", "\\|").replace("\n", " ")
                ver = {True: "true", False: "false", None: "—"}.get(it.get("verified"), "—")
                detail = str(it.get("reason") or why or "")
                detail = detail.replace("|", "\\|").replace("\n", " ")
                changed = " (当时=%s)" % it.get("stored_verified") if it.get("changed_since_turn") else ""
                lines.append("| %d | %s | %s%s | %s | %s | %s |"
                             % (i, it.get("kind") or "", ver, changed,
                                it.get("status") or "", q[:200], detail[:200]))
    return "\n".join(lines) + "\n"
