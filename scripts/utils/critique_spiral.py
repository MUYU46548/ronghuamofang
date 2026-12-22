# -*- coding: utf-8 -*-
"""否定螺旋（critique spiral）：把严厉批评记成一条可收敛的链，而不是一张骂声清单。

**已被 `utils/critique_map.py` 取代（2026-12-12）。本文件仅保留作对照，勿再接主线。**
替换原因见 `docs/否定螺旋-既有实现调研-20261212.md`：自造 scope+level 表达不了问题升级，
单向推翻会让作废结论继续当现行。

## 为什么不能只记"被否了什么"

作者推翻 AI 递来的东西时，否的层次不同：

- **root（根基）**：这本书的前提就错了、主题是假的、人物动机不成立。
- **structure（结构）**：这一章的因果断了、这条线该删、这个转折是硬凑。
- **surface（表层）**：这个词用错了、这句像 AI、这段该收住。

如果只记"某条建议被否"，三种层次混在一起，结果是：根基上被推翻的东西过两天又被当成建议提出来，
而表层的小修小改淹没掉真正重要的那几次根基否定。

螺旋的记法是：**每条批评都带上"它推翻了什么"和"推翻之后还剩下什么"**。
于是同一目标被反复否的过程就成了一条链（turns），链的末尾留下的是"经得住质疑的那一条"。
多次之后，未被推翻的命题集合（survivors）就是这本书收敛出来的核心。

## 收敛判据（必须诚实，不能装作能证明）

`convergence()` 是启发式，只回答三件事：

- 最近几次批评是否仍在动根基（`root-unstable`）；
- 根基已稳、批评开始下移（`converging`）；
- 最近一段只剩表层问题且已留下幸存命题（`stable`）。

它不是"证明作品有灵魂"，只是给出可以被人反驳的量化信号。

## 数据形状（本模块自己定义，不假设任何外部格式）

    data/critique/spiral.jsonl     一行一条，只追加

    {"id": "c-20261212-221500-a1b2c3",
     "scope": "book|chapter|term",      # 粒度：整本书 / 某一章 / 某个词
     "chapter": 3,                      # scope=chapter/term 时有意义
     "term": "踩镲",                    # scope=term 时必填
     "target": "AI 提议把这段按去 AI 味重写",   # 被否的东西
     "critique": "那是作者亲笔",         # 用户原话，必填
     "level": "root|structure|surface", # 这一否动的是哪一层
     "overturns": "这段是 AI 味",        # 被推翻的命题，可空
     "survives": "作者亲笔的比喻不能动",  # 推翻后仍然成立的，可空
     "raw": "作者原话全文",              # 可选，保留语气
     "at": "2026-12-12T22:15:00"}

`critique` 与 `target` 必填：没写清"否的是什么"，这条账无法进入螺旋。

用法：

    python -m utils.critique_spiral --root . record --scope book --level root \\
        --target "整本书的前提" --critique "这个前提是假的" --overturns "xxx" --survives "yyy"
    python -m utils.critique_spiral --root . spiral
    python -m utils.critique_spiral --root . survivors
    python -m utils.critique_spiral --root . convergence
    python -m utils.critique_spiral --root . prompt
    python -m utils.critique_spiral --root . banned
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
from pathlib import Path

REL_PATH = Path("data") / "critique" / "spiral.jsonl"

SCOPES = ("book", "chapter", "term")
LEVELS = ("root", "structure", "surface")
SCOPE_LABELS = {"book": "整本", "chapter": "章", "term": "词"}
LEVEL_LABELS = {"root": "根基", "structure": "结构", "surface": "表层"}
LEVEL_RANK = {"root": 3, "structure": 2, "surface": 1}

#: 推翻关系优先用条目 id 引用（`overturns` 里写 c-2026...），精确、不猜；
#: 写成自由文本时只做字面包含匹配，并标注是近似。
_ENTRY_ID = re.compile(r"c-\d{8}-\d{6}-[0-9a-f]{6}")


# ---------------------------------------------------------------- 基础
def path_of(root="."):
    return Path(root) / REL_PATH


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _norm(text):
    """比较用归一：只留汉字/字母/数字。"""
    return "".join(re.findall(r"[A-Za-z0-9\u4e00-\u9fff]+", str(text or "")))


def _clip(text, n=120):
    s = " ".join(str(text or "").split())
    return s if len(s) <= n else s[:n] + "…"


def _new_id(target, at, n):
    h = hashlib.sha1(("%s|%s|%d" % (target, at, n)).encode("utf-8")).hexdigest()[:6]
    return "c-%s-%s" % (time.strftime("%Y%m%d-%H%M%S"), h)


# ---------------------------------------------------------------- 记
def record(root=".", scope="book", critique="", target="", *, level="surface",
           chapter=None, term="", overturns="", survives="", raw="", target_key=""):
    """追加一条批评。返回写入的 dict。

    必填：`critique`（为什么错）、`target`（否的是什么）。缺一个就拒绝 ——
    这条账一旦进不了螺旋，就只是一句气话。
    """
    if scope not in SCOPES:
        raise ValueError("scope 只能是 %s" % " / ".join(SCOPES))
    if level not in LEVELS:
        raise ValueError("level 只能是 %s（根基 / 结构 / 表层）" % " / ".join(LEVELS))
    critique = str(critique or "").strip()
    target = str(target or "").strip()
    if not critique:
        raise ValueError("批评必须写理由：只说'不行'进不了螺旋")
    if not target:
        raise ValueError("必须指明被否的是什么（target 不能为空）")
    if scope in ("chapter", "term") and chapter in (None, ""):
        raise ValueError("scope=%s 时必须给 chapter" % scope)
    if scope == "term" and not str(term or "").strip():
        raise ValueError("scope=term 时必须给 term")

    at = _now()
    existing = _read_all(root)
    entry = {
        "id": _new_id(target, at, len(existing)),
        "scope": scope,
        "chapter": int(chapter) if chapter not in (None, "") else None,
        "term": str(term or "").strip(),
        "target": target,
        "target_key": str(target_key or "").strip(),
        "critique": critique,
        "level": level,
        "overturns": str(overturns or "").strip(),
        "survives": str(survives or "").strip(),
        "raw": str(raw or "").strip(),
        "at": at,
    }
    p = path_of(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


def _read_all(root="."):
    """读原始行（含坏行占位），供 record 计数与内部使用。"""
    p = path_of(root)
    if not p.exists():
        return []
    out = []
    for line in p.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if not s:
            continue
        try:
            obj = json.loads(s)
        except ValueError:
            continue
        if isinstance(obj, dict) and obj.get("target"):
            out.append(obj)
    return out


def load(root="."):
    """读全部条目。坏行计数返回，不静默丢。"""
    p = path_of(root)
    if not p.exists():
        return [], []
    entries, broken = [], []
    for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
        s = line.strip()
        if not s:
            continue
        try:
            obj = json.loads(s)
        except ValueError:
            broken.append((i, "不是合法 JSON"))
            continue
        if not isinstance(obj, dict) or not obj.get("target"):
            broken.append((i, "缺 target"))
            continue
        if obj.get("level") not in LEVELS:
            broken.append((i, "level 取值非法：%s" % obj.get("level")))
            continue
        entries.append(obj)
    return entries, broken


# ---------------------------------------------------------------- 螺旋
def spiral(root=".", min_turns=2):
    """按 target 归组，输出被反复否定的链。只返回 turns >= min_turns 的组。"""
    entries, _ = load(root)
    groups = {}
    for e in entries:
        key = e.get("target_key") or _norm(e["target"])
        groups.setdefault(key, []).append(e)

    out = []
    for key, rows in groups.items():
        rows.sort(key=lambda x: x.get("at") or "")
        if len(rows) < min_turns:
            continue
        deepest = max(rows, key=lambda x: LEVEL_RANK.get(x["level"], 0))
        last = rows[-1]
        out.append({
            "target": rows[0]["target"],
            "turns": len(rows),
            "deepest_level": deepest["level"],
            "final_survivor": last.get("survives") or "",
            "last_critique": last.get("critique") or "",
            "rows": rows,
        })
    out.sort(key=lambda x: (-x["turns"], -LEVEL_RANK.get(x["deepest_level"], 0)))
    return out


# ---------------------------------------------------------------- 幸存集
def survivors(root="."):
    """未被后续否定推翻的命题。

    口径（启发式，必须说明）：某条 `survives` 如果出现在之后任意一条 `overturns` 里，
    视为被承销；其余保留。不做语义推断，只做包含判断 —— 判不准就保留，交给人。
    """
    entries, _ = load(root)
    entries.sort(key=lambda x: x.get("at") or "")
    rows = []
    for i, e in enumerate(entries):
        s = str(e.get("survives") or "").strip()
        if not s:
            continue
        sn = _norm(s)
        killed_by, how = None, ""
        for later in entries[i + 1:]:
            text = str(later.get("overturns") or "")
            if e.get("id") and e["id"] in _ENTRY_ID.findall(text):
                killed_by, how = later, "id"
                break
            on = _norm(text)
            if on and sn and (sn in on or on == sn):
                killed_by, how = later, "text"
                break
        rows.append({"survives": s, "source": e, "killed_by": killed_by,
                     "killed_by_how": how})
    return rows


def live_survivors(root="."):
    """只保留没被推翻的，按来源时间去重。"""
    seen, out = set(), []
    for r in survivors(root):
        if r["killed_by"]:
            continue
        k = _norm(r["survives"])
        if k in seen:
            continue
        seen.add(k)
        out.append(r)
    return out


# ---------------------------------------------------------------- 收敛
def convergence(root=".", tail=5):
    """否定螺旋的收敛信号。三态：root-unstable / converging / stable。

    规则（全部可被人反驳，不假装是证明）：
      - 最近 tail 条里出现 root 否定 → root-unstable（根基还在动）
      - 最近 3 条无 root，且 tail 内 surface 占比 >= 0.6 → stable
      - 其余 → converging
    """
    entries, _ = load(root)
    entries.sort(key=lambda x: x.get("at") or "")
    n = len(entries)
    if not n:
        return {"state": "empty", "rounds": 0, "tail_levels": [],
                "surface_ratio": 0.0, "live_survivors": 0}
    t = entries[-min(tail, n):]
    levels = [e["level"] for e in t]
    surface_ratio = levels.count("surface") / float(len(levels))
    recent3 = [e["level"] for e in entries[-3:]]
    # 只看最近 3 条：早期的根基否定不该让状态永远停在 unstable
    if any(lv == "root" for lv in recent3):
        state = "root-unstable"
    elif recent3.count("surface") >= 2 and surface_ratio >= 0.6 and live_survivors(root):
        state = "stable"
    else:
        state = "converging"
    return {
        "state": state,
        "rounds": n,
        "tail_levels": levels,
        "surface_ratio": round(surface_ratio, 2),
        "live_survivors": len(live_survivors(root)),
    }


# ---------------------------------------------------------------- 词级
def banned_terms(root="."):
    """被否过的词（按词归组，取最后一次批评当理由）。写作时可当禁用串。"""
    entries, _ = load(root)
    rows = {}
    for e in entries:
        if e.get("scope") != "term":
            continue
        k = _norm(e.get("term") or "")
        if not k:
            continue
        cur = rows.get(k)
        if not cur or (e.get("at") or "") >= (cur.get("at") or ""):
            rows[k] = e
    out = sorted(rows.values(), key=lambda x: x.get("at") or "")
    return [{"term": e["term"], "reason": e["critique"], "chapter": e.get("chapter"),
             "level": e["level"], "at": e.get("at")} for e in out]


# ---------------------------------------------------------------- 注入
def for_prompt(root=".", max_chars=1500):
    """给下一次讨论 / 写作的注入块：已推翻的别再提，幸存核心要守住。"""
    entries, _ = load(root)
    if not entries:
        return ""
    entries.sort(key=lambda x: x.get("at") or "")
    lines = ["以下是这本书的否定史，按时间排列。被推翻的不要再提，留下的是必须守住的。"]
    for e in entries:
        seg = "- [%s/%s] 否掉：%s —— 批评：%s" % (
            SCOPE_LABELS.get(e["scope"], e["scope"]),
            LEVEL_LABELS.get(e["level"], e["level"]),
            _clip(e["target"], 60), _clip(e["critique"], 80))
        if e.get("overturns"):
            seg += "；推翻：%s" % _clip(e["overturns"], 60)
        if e.get("survives"):
            seg += "；留下：%s" % _clip(e["survives"], 60)
        if sum(len(x) + 1 for x in lines) + len(seg) > max_chars:
            lines.append("- ……（更早的 %d 条见 data/critique/spiral.jsonl）" % len(entries))
            break
        lines.append(seg)
    live = live_survivors(root)
    if live:
        lines.append("")
        lines.append("经得住质疑的核心：")
        for r in live:
            lines.append("- %s" % _clip(r["survives"], 100))
    return "\n".join(lines)


# ---------------------------------------------------------------- CLI
def main(argv=None):
    ap = argparse.ArgumentParser(description="否定螺旋（独立原型，只写 data/critique/）")
    ap.add_argument("--root", default=".")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("record", help="记一条批评")
    p.add_argument("--scope", default="book", choices=list(SCOPES))
    p.add_argument("--level", default="surface", choices=list(LEVELS))
    p.add_argument("--target", required=True, help="被否的是什么")
    p.add_argument("--target-key", dest="target_key", default="",
                   help="同一件事的稳定键（换个说法否同一件事时用它归组）")
    p.add_argument("--critique", required=True, help="为什么错（作者原话）")
    p.add_argument("--chapter", type=int)
    p.add_argument("--term", default="")
    p.add_argument("--overturns", default="", help="被推翻的命题")
    p.add_argument("--survives", default="", help="推翻后仍然成立的")
    p.add_argument("--raw", default="")

    sub.add_parser("spiral", help="被反复否定的链")
    sub.add_parser("survivors", help="未被推翻的命题")
    sub.add_parser("convergence", help="收敛信号")
    sub.add_parser("banned", help="被否过的词")
    sub.add_parser("prompt", help="注入块")

    a = ap.parse_args(argv)
    root = a.root

    if a.cmd == "record":
        try:
            e = record(root, a.scope, a.critique, a.target, level=a.level,
                       chapter=a.chapter, term=a.term, overturns=a.overturns,
                       survives=a.survives, raw=a.raw, target_key=a.target_key)
        except ValueError as exc:
            print("拒绝记录：%s" % exc)
            return 2
        print("已记 %s（%s/%s）" % (e["id"], e["scope"], e["level"]))
        return 0

    if a.cmd == "spiral":
        rows = spiral(root)
        if not rows:
            print("还没有被反复否定的东西（需要同一目标至少 2 次）")
            return 0
        for r in rows:
            print("目标：%s（%d 次，最深到%s）" % (
                _clip(r["target"], 60), r["turns"], LEVEL_LABELS[r["deepest_level"]]))
            for t in r["rows"]:
                print("  - [%s] %s" % (LEVEL_LABELS[t["level"]], _clip(t["critique"], 70)))
            if r["final_survivor"]:
                print("  留下：%s" % _clip(r["final_survivor"], 80))
            print("")
        return 0

    if a.cmd == "survivors":
        live = live_survivors(root)
        if not live:
            print("还没有留下任何命题（批评里没写 survives，或全被推翻了）")
            return 0
        for r in live:
            print("- %s  ← %s" % (_clip(r["survives"], 100), r["source"]["id"]))
        killed = [r for r in survivors(root) if r["killed_by"]]
        if killed:
            print("\n被后来推翻的 %d 条：" % len(killed))
            for r in killed:
                how = "精确引用" if r["killed_by_how"] == "id" else "字面近似"
                print("- %s  ← 被 %s 推翻（%s）"
                      % (_clip(r["survives"], 60), r["killed_by"]["id"], how))
        return 0

    if a.cmd == "convergence":
        c = convergence(root)
        label = {"empty": "账是空的", "root-unstable": "根基还在被推翻，未收敛",
                 "converging": "批评开始下移，正在收敛",
                 "stable": "只剩表层问题，且已留下核心"}.get(c["state"], c["state"])
        print("状态：%s（%s）" % (c["state"], label))
        print("轮次 %d | 最近 %d 次层级（从早到晚）%s | 表层占比 %.2f | 幸存核心 %d"
              % (c["rounds"], len(c["tail_levels"]), " -> ".join(c["tail_levels"]),
                 c["surface_ratio"],
                 c["live_survivors"]))
        return 0

    if a.cmd == "banned":
        rows = banned_terms(root)
        if not rows:
            print("还没有词级否定")
            return 0
        for r in rows:
            print("- 词：%s —— 理由：%s" % (r["term"], _clip(r["reason"], 80)))
        return 0

    if a.cmd == "prompt":
        block = for_prompt(root)
        print(block or "（账是空的）")
        return 0

    return 1


if __name__ == "__main__":
    sys.exit(main())
