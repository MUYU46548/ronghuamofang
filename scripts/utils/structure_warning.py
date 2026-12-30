# -*- coding: utf-8 -*-
"""结构预警 + 补丁配额（P2-2，2026-12-30）。

## 防什么（OB35 血账）

- **先大砍后大补**：同一问题靠加 ≥3 段 / ≥800 汉字去圆 → 停手，回讨论“地基是不是错了”。
- **字数偏离细纲**：每章相对细纲目标 >15% → 标“结构异常”，要作者确认后再写。
- **单轮大改**：一轮增删 >20% 或新增 ≥3 段 → 标“结构异常”，落结构预警账本。
- **章节完成度**：不只看字数，还看章大纲点名的**人物 / 场景 / 事件**是否闭环；
  强判据缺失才报，弱判据只标“需你过目”（沿用 `chapter_function` 同一把尺）。

## 数据

`data/state/structure_warnings.json`：
`warnings:[{id, at, chapter, source, needs_confirm, confirmed, ...}]`
——**未确认的警告会挡住该章下一次写作**（stage4 章前检查）；确认后放行。
只报告、不自动改正文；阈值只在 `THRESHOLDS` 一处。
"""
from __future__ import annotations

import difflib
import hashlib
import json
import re
import time
from pathlib import Path

from utils.file_io import read_text, write_text
from utils.prose_metrics import paragraphs, strip_body
from utils.word_count import count_cn_words
from utils import anchor_guard, chapter_function, sections

WARN_REL = Path("data") / "state" / "structure_warnings.json"
OUTLINE_DIR = Path("data") / "outline" / "chapters"
TARGET_RE = re.compile(r"目标字数\s*[：:]\s*(\d+)")
THRESHOLDS = {
    "outline_deviation_pct": 15.0,
    "round_change_pct": 20.0,
    "round_new_paragraphs": 3,
    "patch_new_paragraphs": 3,
    "patch_new_chars": 800,
}


def path(root="."):
    return Path(root) / WARN_REL


def _now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _load(root="."):
    p = path(root)
    res = {"exists": p.is_file(), "ok": True, "state": {"version": 1, "warnings": []},
           "error": ""}
    if not p.is_file():
        return res
    try:
        data = json.loads(read_text(p))
    except Exception as e:                                     # noqa: BLE001
        res.update({"ok": False, "error": "structure_warnings.json 读不出（%s: %s）"
                    % (type(e).__name__, str(e)[:120])})
        return res
    if not isinstance(data, dict) or not isinstance(data.get("warnings"), list):
        res.update({"ok": False, "error": "structure_warnings.json 顶层缺 warnings 数组"})
        return res
    res["state"] = data
    return res


def _save(root, state):
    p = path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    write_text(p, json.dumps(state, ensure_ascii=False, indent=2) + "\n")
    return p


# ---------------------------------------------------------------- 目标字数 / 完成度
def target_words(root=".", n=1):
    """细纲目标：节目标合计 > 细纲目标字数字段 > 章字数区间中值。"""
    op = Path(root) / OUTLINE_DIR / ("%02d.md" % int(n))
    if op.is_file():
        txt = read_text(op)
        try:
            secs = sections.parse_outline_sections(txt)
            total = sum(int(s.get("target") or 0) for s in secs)
            if total:
                return total, "节目标合计"
        except Exception:                                      # noqa: BLE001
            pass
        m = TARGET_RE.search(txt)
        if m:
            return int(m.group(1)), "细纲目标字数"
    lo, hi = 4000, 7200
    try:
        from utils.config_io import load_config_yaml
        proj = load_config_yaml(str(Path(root) / "config" / "project.yaml")) or {}
        cfg = load_config_yaml(str(Path(root) / "config" / "system.yaml")) or {}
        tw = ((proj.get("book") or {}).get("target_words")
              or (cfg.get("chapter") or {}).get("target_words"))
        if isinstance(tw, (list, tuple)) and len(tw) >= 2:
            lo, hi = int(tw[0]), int(tw[1])
    except Exception:                                          # noqa: BLE001
        pass
    return int(round((lo + hi) / 2.0)), "章字数区间中值"


def chapter_report(root=".", n=1, body_text=None):
    """单章结构报告：字数偏离 + 目标闭环 + 伏笔超期。只报告，不改正文。"""
    n = int(n)
    if body_text is None:
        body_text, layer = anchor_guard.chapter_text(root, n)
    else:
        layer = ""
    text = str(body_text or "")
    hanzi = count_cn_words(strip_body(text))
    target, tsource = target_words(root, n)
    dev = round((hanzi - target) / target * 100, 1) if target else None
    warnings = []
    if dev is not None and abs(dev) > THRESHOLDS["outline_deviation_pct"]:
        warnings.append({
            "code": "outline_deviation",
            "detail": "第 %d 章 %d 汉字，相对细纲目标 %d 偏离 %+.1f%%（线 ±%.0f%%）"
                      % (n, hanzi, target, dev,
                         THRESHOLDS["outline_deviation_pct"]),
            "severity": "warn", "target_source": tsource,
        })
    goal = {}
    try:
        goal = chapter_function.check_chapter(n, root)
    except Exception as e:                                     # noqa: BLE001
        goal = {"notes": ["章职能核查没跑起来：%s: %s" % (type(e).__name__, str(e)[:80])]}
    strong_miss = []
    for c in goal.get("checks") or []:
        if c.get("level") == "strong" and (c.get("miss") or []):
            strong_miss.append({"field": c.get("field"), "miss": c.get("miss")})
    needs = goal.get("needs_attention") or []
    goals_closed = (not strong_miss) and (not needs) and bool(text.strip())
    if not goals_closed and text.strip():
        warnings.append({
            "code": "goals_open",
            "detail": "章目标未闭环：强判据缺 %s；需你过目 %d 条"
                      % (strong_miss or "无", len(needs)),
            "severity": "warn",
        })
    overdue = []
    try:
        from utils import foreshadow_ledger as fl
        led = fl.list_ledger(root)
        overdue = led.get("overdue_ids") or []
        if overdue:
            warnings.append({
                "code": "foreshadow_overdue",
                "detail": "伏笔账有 %d 条超期未收（%s）"
                          % (len(overdue), "、".join(overdue[:5])),
                "severity": "warn",
            })
    except Exception:                                          # noqa: BLE001
        overdue = []
    return {
        "ok": True, "chapter": n, "layer": layer, "hanzi": hanzi,
        "target": target, "target_source": tsource, "deviation_pct": dev,
        "warnings": warnings,
        "goals": {"closed": goals_closed, "strong_miss": strong_miss,
                  "needs_attention": needs,
                  "checks": goal.get("checks") or [],
                  "notes": goal.get("notes") or []},
        "foreshadow_overdue": overdue,
        "active": True,
    }


# ---------------------------------------------------------------- 单轮大改 / 补丁配额
def _norm_paras(text):
    return [re.sub(r"\s+", "", p) for p in paragraphs(text or "")]


def check_round(before_text, after_text, chapter=None):
    """一轮改动的结构预警：增删 >20% / 新增 ≥3 段 / 补丁配额（≥3 段或 ≥800 字）。"""
    b = str(before_text or "")
    a = str(after_text or "")
    bh = count_cn_words(strip_body(b))
    ah = count_cn_words(strip_body(a))
    pb, pa = _norm_paras(b), _norm_paras(a)
    sm = difflib.SequenceMatcher(a=pb or [""], b=pa or [""], autojunk=False)
    added_paras = removed_paras = 0
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag in ("insert", "replace"):
            added_paras += (j2 - j1)
        if tag in ("delete", "replace"):
            removed_paras += (i2 - i1)
    added_hanzi = max(0, ah - bh)
    change_pct = round((ah - bh) / bh * 100, 1) if bh else None
    warnings = []
    if bh > 0 and change_pct is not None and abs(change_pct) > THRESHOLDS["round_change_pct"]:
        warnings.append({
            "code": "round_change_pct",
            "detail": "单轮汉字 %d → %d（%+.1f%%，线 ±%.0f%%）"
                      % (bh, ah, change_pct, THRESHOLDS["round_change_pct"]),
            "severity": "warn",
        })
    if added_paras >= THRESHOLDS["round_new_paragraphs"]:
        warnings.append({
            "code": "round_new_paragraphs",
            "detail": "单轮新增 %d 段（线 %d 段）"
                      % (added_paras, THRESHOLDS["round_new_paragraphs"]),
            "severity": "warn",
        })
    patch_quota = (added_paras >= THRESHOLDS["patch_new_paragraphs"]
                   or added_hanzi >= THRESHOLDS["patch_new_chars"])
    if patch_quota:
        warnings.append({
            "code": "patch_quota",
            "detail": "这一轮靠新增 %d 段 / %d 汉字去圆（配额 %d 段 / %d 字）"
                      "—— 先停手回讨论：是地基错了，还是只该修一处？"
                      % (added_paras, added_hanzi,
                         THRESHOLDS["patch_new_paragraphs"],
                         THRESHOLDS["patch_new_chars"]),
            "severity": "stop",
        })
    return {
        "ok": True, "applicable": bool(b.strip()) or bool(a.strip()),
        "chapter": chapter,
        "hanzi_before": bh, "hanzi_after": ah, "added_hanzi": added_hanzi,
        "change_pct": change_pct,
        "added_paragraphs": added_paras, "removed_paragraphs": removed_paras,
        "patch_quota": bool(patch_quota),
        "warnings": warnings,
        "needs_confirm": bool(warnings),
    }


def _entry_id(chapter, text):
    return "warn-%s-%s" % (
        time.strftime("%Y%m%d_%H%M%S"),
        hashlib.sha256(("%s|%s|%s" % (chapter, time.time_ns(), text[:80]))
                       .encode("utf-8")).hexdigest()[:8])


def record_round(root=".", chapter=None, before_text="", after_text="",
                 source="", meta=None):
    """单轮大改预警落账；无预警返回 None。新预警需要作者确认。"""
    r = check_round(before_text, after_text, chapter=chapter)
    if not (r.get("needs_confirm") and r.get("warnings")):
        return None
    loaded = _load(root)
    if not loaded["ok"]:
        raise ValueError(loaded.get("error") or "structure_warnings.json 读不出")
    state = loaded["state"]
    entry = {
        "id": _entry_id(chapter, after_text),
        "at": _now(),
        "chapter": chapter,
        "source": str(source or ""),
        "needs_confirm": True,
        "confirmed": False,
        "confirmed_by": "", "confirmed_at": "", "confirm_note": "",
        "patch_quota": r["patch_quota"],
        "change_pct": r["change_pct"],
        "added_hanzi": r["added_hanzi"],
        "added_paragraphs": r["added_paragraphs"],
        "warnings": r["warnings"],
        "meta": meta or {},
    }
    state.setdefault("warnings", []).append(entry)
    _save(root, state)
    return entry


def pending(root=".", chapter=None):
    loaded = _load(root)
    if not loaded["ok"]:
        return {"ok": False, "error": loaded.get("error"), "items": []}
    items = [w for w in (loaded["state"].get("warnings") or [])
             if isinstance(w, dict) and w.get("needs_confirm")
             and not w.get("confirmed")
             and (chapter is None or int(w.get("chapter") or 0) == int(chapter))]
    return {"ok": True, "items": items, "error": ""}


def block_for_chapter(root=".", chapter=1):
    """stage4 章前闸：有未确认预警 → 返回 items（调用方应拒发写作并提示确认）。"""
    return pending(root, chapter).get("items") or []


def confirm(root=".", warn_id="", by="作者", note=""):
    loaded = _load(root)
    if not loaded["ok"]:
        return False, loaded.get("error") or "读不出结构预警账"
    state = loaded["state"]
    for w in state.get("warnings") or []:
        if isinstance(w, dict) and w.get("id") == warn_id:
            w["confirmed"] = True
            w["confirmed_by"] = str(by or "作者")
            w["confirmed_at"] = _now()
            w["confirm_note"] = str(note or "")
            _save(root, state)
            return True, w
    return False, "找不到预警：%s" % warn_id


def report(root=".", chapter=None, chapters=None):
    """结构报告：结构预警账 + 各章字数偏离/目标闭环。"""
    loaded = _load(root)
    rows = []
    if chapter:
        nums = [int(chapter)]
    elif chapters:
        nums = [int(x) for x in chapters]
    else:
        d = Path(root) / "data" / "chapters"
        found = set()
        for layer in ("refined", "checked", "raw"):
            sub = d / layer
            if sub.is_dir():
                found.update(int(p.stem) for p in sub.glob("*.md")
                             if p.stem.isdigit())
        nums = sorted(found)
    for n in nums:
        rows.append(chapter_report(root, n))
    p = pending(root, chapter=int(chapter) if chapter else None)
    return {
        "ok": bool(loaded["ok"]),
        "active": loaded["exists"] or bool(rows),
        "error": loaded.get("error", ""),
        "thresholds": THRESHOLDS,
        "warnings": loaded["state"].get("warnings", []) if loaded["ok"] else [],
        "pending": p.get("items") or [],
        "chapters": rows,
    }


def render(d):
    d = d or {}
    lines = ["结构预警（补丁配额 / 字数偏离 / 目标闭环）"]
    th = d.get("thresholds") or THRESHOLDS
    lines.append("阈值：偏细纲 ±%.0f%% · 单轮增删 ±%.0f%% · 新增 ≥%d 段 · 补丁 ≥%d 段/≥%d 字"
                 % (th.get("outline_deviation_pct", 15),
                    th.get("round_change_pct", 20),
                    th.get("round_new_paragraphs", 3),
                    th.get("patch_new_paragraphs", 3),
                    th.get("patch_new_chars", 800)))
    pend = d.get("pending") or []
    lines.append("待确认预警：%d 条" % len(pend))
    for w in pend:
        lines.append("  · [%s] 第 %s 章 %s" % (
            w.get("id"), w.get("chapter"),
            "；".join(x.get("detail") or "" for x in w.get("warnings") or [])))
    for r in d.get("chapters") or []:
        dev = r.get("deviation_pct")
        lines.append(
            "  第 %s 章：%d 汉字 / 目标 %s（%s）· 偏离 %s · 目标闭环 %s"
            % (r.get("chapter"), r.get("hanzi"), r.get("target"),
               r.get("target_source"), ("%+.1f%%" % dev) if dev is not None else "—",
               "是" if (r.get("goals") or {}).get("closed") else "否"))
        for w in r.get("warnings") or []:
            lines.append("      - " + str(w.get("detail") or ""))
        for m in (r.get("goals") or {}).get("strong_miss") or []:
            lines.append("      - 目标缺：%s %s" % (m.get("field"), m.get("miss")))
    return "\n".join(lines)
