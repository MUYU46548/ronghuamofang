# -*- coding: utf-8 -*-
"""世界规则闸（2026-12-05）—— 零 token、确定性，专治“设定里没有的东西被写进正文”。

## 为什么要这一层（作者原话，隔壁项目当场抓出的三个硬伤）

> “很多很浅显的问题都靠我骂，AI 自己根本抓不出来。”
>
> 例：整本书是**配给制、货币已废除**，正文里却写“打扫是外包的”——外包暗示市场契约、
> 付费服务、法人主体，在这个世界里根本没有立足点。模型不觉得有问题，判据也一条都没问。

绒花墨坊原来的判据全在管**格式与结构**：字数、六项结构指标、引句能否命中原文、病灶词词表。
**没有一条在问“这句话和本书的世界规则矛盾吗”。** 这一层就是补那条：

1. 作者（或阶段 1 的设定集）在 `config/world_rules.yaml` 写清硬规则与**违禁词**；
2. 写作前把规则注入任务书（别让模型先写错再改）；
3. 写完后扫三层稿，命中就点名：哪条规则、哪个词、第几行、原句。

## 为什么用词表而不是语义判断

作者已经拍过板（总账 D5）：**语义级正典冲突不做** —— 模型判不可靠，误判代价是把对的改错。
词表是作者自己写的、可复算、可解释：命中了就是命中，没命中也不假装通过（空表要明说）。

## 边界（如实声明）

- 只查**词面**：文中没出现违禁词，不代表世界规则没被违反（可能换了说法）；
- 只在**有规则表**时有意义：没写规则 = 没这层保护，报告要明说“没有规则表”，不许报 0 冒充通过；
- 只报不改：怎么换词是作者的决定，本模块一个字都不改正文。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

RULES_REL = "config/world_rules.yaml"
SETTING_REL = "data/setting/setting.json"
LAYER_DIRS = ("data/chapters/refined", "data/chapters/checked", "data/chapters/raw")
MAX_LINES_PER_TERM = 3


def rules_path(root=".") -> Path:
    return Path(root) / RULES_REL


def _norm_rule(it: Dict[str, Any], i: int) -> Optional[Dict[str, Any]]:
    """一条规则归一化；缺 forbidden 的不算（返回 None）。"""
    if not isinstance(it, dict):
        return None
    terms = [str(t).strip() for t in (it.get("forbidden") or []) if str(t).strip()]
    if not terms:
        return None
    return {
        "name": str(it.get("name") or "规则%d" % i).strip(),
        "statement": str(it.get("statement") or "").strip(),
        "forbidden": terms,
        "prefer": [str(t).strip() for t in (it.get("prefer") or []) if str(t).strip()],
        "severity": str(it.get("severity") or "error").strip().lower(),
    }


def _merge(rules: List[Dict[str, Any]], extra: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """两处规则合并：同名同词去重，prefer 取并集。

    为什么要合并而不是“后者覆盖前者”：作者可能把“世界规则”写在设定集里（跟着书走），
    把“这本书临时不要写的词”写在 config 里 —— 两边都该生效，谁覆盖谁都会让其中一份静默失效。
    """
    by_key = {}
    for r in list(rules) + list(extra):
        key = (r["name"], tuple(sorted(r["forbidden"])))
        if key in by_key:
            old = by_key[key]
            old["prefer"] = sorted(set(old["prefer"]) | set(r["prefer"]))
            old["statement"] = old["statement"] or r["statement"]
            continue
        by_key[key] = dict(r)
    return list(by_key.values())


def load_rules(root=".") -> Dict[str, Any]:
    """读两处规则并合并：

    1. `config/world_rules.yaml` —— 工作区级（作者手写，最灵活）；
    2. `data/setting/setting.json` 的 `world.rules` —— 跟书走（阶段 1 / 成书提炼产出的设定集）。

    返回 `{"rules": [...], "source": "config"|"setting"|"both"|"none", "error": str}`。
    **一条规则都没有不是错误，但要明说** —— 空表与“查过了没问题”是两件事。
    """
    rules: List[Dict[str, Any]] = []
    sources: List[str] = []
    errors: List[str] = []

    p = rules_path(root)
    if p.is_file():
        try:
            from utils.config_io import load_config_yaml
            raw = load_config_yaml(str(p)) or {}
            items = raw.get("rules") or []
            if not isinstance(items, list):
                errors.append("world_rules.yaml 的 rules 必须是列表")
                items = []
            got = [x for i, it in enumerate(items, 1) if (x := _norm_rule(it, i))]
            if items and not got:
                errors.append("world_rules.yaml 里没有可用规则"
                              "（每条都要是 map 且带 forbidden 列表）")
            if got:
                rules = _merge(rules, got)
                sources.append("config")
        except Exception as e:                                 # noqa: BLE001
            errors.append("world_rules.yaml 读不了（%s: %s）" % (type(e).__name__, e))

    sp = Path(root) / SETTING_REL
    if sp.is_file():
        try:
            import json
            data = json.loads(sp.read_text(encoding="utf-8")) or {}
            items = ((data.get("world") or {}).get("rules") or [])
            if isinstance(items, list):
                got = [x for i, it in enumerate(items, 1) if (x := _norm_rule(it, i))]
                if got:
                    rules = _merge(rules, got)
                    sources.append("setting")
            elif items:
                errors.append("setting.json 的 world.rules 必须是列表")
        except Exception as e:                                 # noqa: BLE001
            errors.append("setting.json 读不了（%s: %s）" % (type(e).__name__, e))

    source = "both" if len(sources) == 2 else (sources[0] if sources else "none")
    return {"rules": rules, "source": source, "error": "；".join(errors)}


def rules_block(root=".") -> str:
    """写前注入的那一段（阶段 4 任务书用）。没有规则 → 空串。"""
    loaded = load_rules(root)
    if not loaded["rules"]:
        return ""
    out = ["## 本书世界规则（违反即废稿）", ""]
    for r in loaded["rules"]:
        if r.get("severity") == "warn":
            out.append("- [建议] %s：%s" % (r["name"], r["statement"] or ""))
        else:
            out.append("- %s：%s" % (r["name"], r["statement"] or ""))
        out.append("  不许出现：%s" % " / ".join(r["forbidden"]))
        if r.get("prefer"):
            out.append("  该说：%s" % " / ".join(r["prefer"]))
    out += ["", "写完本章前自己扫一遍：上面“不许出现”的词一个都不能留。"]
    return "\n".join(out) + "\n"


def scan_text(text: str, rules: List[Dict[str, Any]]) -> Dict[str, Any]:
    """扫一段正文：每条规则的每个违禁词，记命中次数与前几行。

    中文没有词边界，这里就是**子串匹配**（和病灶词表同一口径）：
    `外包` 会命中 `外包给`，这是要的；“不要把词表搞成隐式正则”也是既有纪律。
    """
    lines = text.splitlines()
    hits: List[Dict[str, Any]] = []
    total = 0
    for rule in rules:
        for term in rule["forbidden"]:
            n = 0
            where: List[Dict[str, Any]] = []
            for i, line in enumerate(lines, 1):
                c = line.count(term)
                if not c:
                    continue
                n += c
                if len(where) < MAX_LINES_PER_TERM:
                    where.append({"line": i, "text": line.strip()[:120]})
            if not n:
                continue
            total += n
            hits.append({
                "rule": rule["name"],
                "statement": rule.get("statement", ""),
                "term": term,
                "count": n,
                "prefer": rule.get("prefer") or [],
                "severity": rule.get("severity", "error"),
                "where": where,
            })
    errors = sum(h["count"] for h in hits if h["severity"] == "error")
    return {"hits": hits, "total": total, "errors": errors}


def pick_chapter_file(chapter: int, root=".") -> Optional[Path]:
    """按 refined > checked > raw 取当前稿（与编辑器“当前稿”同序）。"""
    for rel in LAYER_DIRS:
        p = Path(root) / rel / ("%02d.md" % chapter)
        if p.is_file():
            return p
    p = Path(root) / LAYER_DIRS[0] / ("%d.md" % chapter)
    return p if p.is_file() else None


def scan_chapter(chapter: int, root=".") -> Dict[str, Any]:
    loaded = load_rules(root)
    p = pick_chapter_file(int(chapter), root)
    out: Dict[str, Any] = {
        "chapter": int(chapter),
        "file": str(p) if p else "",
        "rules_source": loaded["source"],
        "rules_error": loaded["error"],
        "rule_count": len(loaded["rules"]),
    }
    if p is None:
        out.update({"status": "no_file", "hits": [], "total": 0, "errors": 0})
        return out
    rep = scan_text(p.read_text(encoding="utf-8", errors="replace"), loaded["rules"])
    out.update(rep)
    out["status"] = "ok" if not loaded["error"] else "rules_error"
    return out


def scan_book(root=".") -> Dict[str, Any]:
    loaded = load_rules(root)
    stems = set()
    for rel in LAYER_DIRS:
        d = Path(root) / rel
        if d.is_dir():
            stems.update(int(f.stem) for f in d.glob("*.md") if f.stem.isdigit())
    chapters = [scan_chapter(n, root) for n in sorted(stems)]
    return {
        "rules_source": loaded["source"],
        "rules_error": loaded["error"],
        "rule_count": len(loaded["rules"]),
        "rules": loaded["rules"],
        "chapters": chapters,
        "total": sum(c.get("total", 0) for c in chapters),
        "errors": sum(c.get("errors", 0) for c in chapters),
    }


def _load_warnings(d: Dict[str, Any], indent: str = "") -> List[str]:
    """规则表本身的问题 —— 单章报告与全书报告都必须带（空 ≠ 通过）。"""
    if d.get("rules_error"):
        return ["%s⚠ 世界规则读不全：%s（**这一层没完整生效，不是通过**）"
                % (indent, d["rules_error"])]
    if int(d.get("rule_count") or 0) == 0:
        return [
            "%s⚠ 没有世界规则（`%s` 与 `%s` 的 `world.rules` 都是空的）"
            % (indent, RULES_REL, SETTING_REL),
            "%s  这层没生效 —— 别把“没命中”当成“没问题”。写法见 config/world_rules.yaml 模板。"
            % indent,
        ]
    return []


def format_report(d: Dict[str, Any]) -> str:
    if "chapters" not in d:
        # 单章（scan_chapter 的结果）：先报规则表状态，再报命中
        return "\n".join(_load_warnings(d) + [_fmt_chapter(d)])
    head = ["世界规则闸：%d 条规则 × %d 章，命中 %d 处（零 token，只报不改）"
            % (d.get("rule_count", 0), len(d.get("chapters") or []), d.get("total", 0))]
    head.extend(_load_warnings(d, indent="  "))
    for c in d.get("chapters") or []:
        head.append(_fmt_chapter(c, indent="  "))
    if not (d.get("chapters") or []):
        head.append("  （没有章节产物：先跑阶段 4）")
    return "\n".join(head)


def _fmt_chapter(c: Dict[str, Any], indent: str = "") -> str:
    if c.get("status") == "no_file":
        return "%s第%-3s 没有正文文件（refined/checked/raw 都没有）" % (indent, c.get("chapter"))
    if c.get("status") == "rules_error":
        return "%s第%-3s 规则表读不了：%s" % (indent, c.get("chapter"), c.get("rules_error"))
    if not c.get("hits"):
        return "%s第%-3s 命中 0 处" % (indent, c.get("chapter"))
    out = ["%s第%-3s 命中 %d 处 · %s" % (indent, c.get("chapter"), c.get("total"),
                                       "、".join("%s×%d" % (h["term"], h["count"])
                                                 for h in c["hits"][:6]))]
    for h in c["hits"]:
        out.append("%s  · [%s] %s×%d%s"
                   % (indent, h["rule"], h["term"], h["count"],
                      ("（建议改用：%s）" % "、".join(h["prefer"])) if h.get("prefer") else ""))
        if h.get("statement"):
            out.append("%s    规则：%s" % (indent, h["statement"]))
        for w in h.get("where") or []:
            out.append("%s    第%d行 %s" % (indent, w["line"], w["text"]))
    return "\n".join(out)
