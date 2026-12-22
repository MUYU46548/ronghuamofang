# -*- coding: utf-8 -*-
"""驳回账（dislike ledger）：把作者骂过的东西落成可注入的账。独立原型，不接主流程。

## 它解决什么

现在作者否定一条建议只留一个时间戳（`discuss_thread.py:544` 写 `dismissed_at`），
否定一段文字没有任何入口，骂系统本身更没有通道。于是下一次讨论、下一轮生成，
同样的东西会被再提一遍 —— 作者会烦到关掉它。

本模块只做三件事：

1. **记**：一条否定 = 一句理由 + 一个目标，追加进 `data/rejects/dislikes.jsonl`，永不覆盖。
2. **看**：`rank` 给出与某句话最接近的历史条目 —— **仅供参考，不作拦截判据**。
   2026-12-12 实测：10 条人类改写只有 1 条过阈值（0.400），字面相似度判不了语义重复。
   真正该用的方式是第 3 条的全文注入，让模型自己避让，而不是让代码判重。
3. **注入**：生成一段可直接塞进讨论简报 / kickoff 的文本，把"已被否 + 理由"整体交给模型。
   这是本模块唯一被验证有效的机制；不注入，账就是死的。

## 为什么是独立模块

- 不 import `discussion` / `discuss_actions` / `discuss_ai`，也不被它们 import。
  接不接、怎么接，是产品决定；本模块只保证自己能单独跑、单独测。
- 不碰 UI、不碰 nf_api、不改任何现有文件。新增的只有一个目录 `data/rejects/`。

## 数据形状（本模块自己定义，不假设任何外部格式）

`data/rejects/dislikes.jsonl`，一行一条，只追加：

    {"id": "d-20261212-220500-a1b2c3", "kind": "text", "claim": "...",
     "reason": "...", "chapter": 3, "para_hash": "", "raw": "作者原话",
     "at": "2026-12-12T22:05:00"}

- `kind` 四选一：`suggestion`（否掉一条建议）/ `text`（说某段是 AI 味、废话）/
  `style`（整章腔调）/ `system`（骂系统本身）。
- `reason` **必填**：没写理由的否定不记 —— 记了也防不住重提，只会变成噪音。
- `claim` 是被否的那句话/那条建议；`raw` 存作者原话，两者分开，避免改写后认不出来。

用法：

    python -m utils.dislike_ledger --root . record --kind text --claim "这句像踩镲" --reason "是作者亲笔"
    python -m utils.dislike_ledger --root . check --claim "这段比喻太 AI"
    python -m utils.dislike_ledger --root . prompt
    python -m utils.dislike_ledger --root . stats
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
from pathlib import Path

REL_PATH = Path("data") / "rejects" / "dislikes.jsonl"
KINDS = ("suggestion", "text", "style", "system")
KIND_LABELS = {
    "suggestion": "被否的建议",
    "text": "被否的文字",
    "style": "被否的腔调",
    "system": "对系统本身的否定",
}


# ---------------------------------------------------------------- 基础
def path_of(root="."):
    return Path(root) / REL_PATH


def _norm(text):
    """比较用归一：只留汉字/字母/数字（与仓库既有口径一致）。"""
    return "".join(re.findall(r"[A-Za-z0-9\u4e00-\u9fff]+", str(text or "")))


def _grams(text, n=2):
    s = _norm(text)
    if len(s) < n:
        return {s} if s else set()
    return {s[i:i + n] for i in range(len(s) - n + 1)}


def similarity(a, b):
    """2-gram 相似度 = max(Jaccard, 包含度)。

    只用 Jaccard 时，换个说法就绕过（实测 0.171 vs 阈值 0.5）。包含度
    （交集 / 较短集合）对改写敏感：同一段实测 0.353，无关句 0.0。
    为保证包含度不被短句刷满分，较短集合少于 5 个 gram 时不参与。
    """
    ga, gb = _grams(a), _grams(b)
    if not ga or not gb:
        return 0.0
    inter = len(ga & gb)
    jaccard = inter / float(len(ga | gb))
    small = min(len(ga), len(gb))
    contain = (inter / float(small)) if small >= 5 else 0.0
    return max(jaccard, contain)


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _new_id(claim, at):
    h = hashlib.sha1(("%s|%s" % (claim, at)).encode("utf-8")).hexdigest()[:6]
    return "d-%s-%s" % (time.strftime("%Y%m%d-%H%M%S"), h)


# ---------------------------------------------------------------- 记
def record(root=".", kind="suggestion", claim="", reason="", *,
           chapter=None, para_hash="", raw=""):
    """追加一条否定。返回写入的 dict。

    `reason` 为空直接拒绝 —— 这是本模块唯一的硬约束：没理由不许记。
    """
    if kind not in KINDS:
        raise ValueError("kind 只能是 %s" % " / ".join(KINDS))
    claim = str(claim or "").strip()
    reason = str(reason or "").strip()
    if not reason:
        raise ValueError("否定必须写理由（没理由的账防不住重提）")
    if not claim:
        raise ValueError("要指明被否的是什么（claim 不能为空）")

    at = _now()
    entry = {
        "id": _new_id(claim, at),
        "kind": kind,
        "claim": claim,
        "reason": reason,
        "chapter": int(chapter) if chapter not in (None, "") else None,
        "para_hash": str(para_hash or ""),
        "raw": str(raw or "").strip(),
        "at": at,
    }
    p = path_of(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


def load(root="."):
    """读全部账。返回 (entries, broken)。坏行不静默丢弃，计数并给出行号。"""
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
        if not isinstance(obj, dict) or not obj.get("claim"):
            broken.append((i, "缺 claim"))
            continue
        entries.append(obj)
    return entries, broken


# ---------------------------------------------------------------- 查
def rank(root=".", claim=""):
    """全部账按相似度降序。CLI 在没命中时用它报"最接近的一条"，不静默放过。"""
    entries, _ = load(root)
    rows = []
    for e in entries:
        score = similarity(claim, e.get("claim") or "")
        raw = float(similarity(claim, e.get("raw") or "")) if e.get("raw") else 0.0
        rows.append({"entry": e, "score": round(max(score, raw), 3)})
    rows.sort(key=lambda r: r["score"], reverse=True)
    return rows


def find_repeat(root=".", claim="", threshold=0.3, limit=5):
    """以前是否否过同样的说法（含换个说法）。返回 [{entry, score}]，降序。"""
    return [r for r in rank(root, claim) if r["score"] >= threshold][:limit]


# ---------------------------------------------------------------- 注入
def for_prompt(root=".", limit=20, max_chars=1200):
    """生成可注入简报的文本块。按类型分组，理由必须在里面。"""
    entries, _ = load(root)
    if not entries:
        return ""
    head = "以下是作者已经否决过的内容，不要再提，也不要换个说法重提："
    lines, used = [head], len(head)
    shown = 0
    for kind in KINDS:
        rows = [e for e in entries if e.get("kind") == kind]
        if not rows:
            continue
        for e in rows:
            if shown >= limit:
                break
            line = "- 【%s】%s —— 理由：%s" % (
                KIND_LABELS[kind], _clip(e["claim"], 80), _clip(e["reason"], 80))
            if used + len(line) + 1 > max_chars:
                break
            lines.append(line)
            used += len(line) + 1
            shown += 1
    rest = len(entries) - shown
    if rest > 0:
        lines.append("- ……另有 %d 条已否，见 data/rejects/dislikes.jsonl" % rest)
    return "\n".join(lines)


def stats(root="."):
    entries, broken = load(root)
    by_kind = {}
    for e in entries:
        by_kind[e.get("kind") or "?"] = by_kind.get(e.get("kind") or "?", 0) + 1
    no_reason = sum(1 for e in entries if not str(e.get("reason") or "").strip())
    return {"total": len(entries), "by_kind": by_kind,
            "broken_lines": len(broken), "reason_missing": no_reason}


def _clip(text, n):
    s = " ".join(str(text or "").split())
    return s if len(s) <= n else s[:n] + "…"


# ---------------------------------------------------------------- CLI
def _print_row(e):
    print("[%s] %s\n    理由：%s%s" % (
        e.get("kind"), _clip(e.get("claim"), 120), _clip(e.get("reason"), 120),
        "（第 %s 章）" % e["chapter"] if e.get("chapter") else ""))
    print("    id=%s at=%s" % (e.get("id"), e.get("at")))


def main(argv=None):
    ap = argparse.ArgumentParser(description="驳回账（独立原型，只写 data/rejects/）")
    ap.add_argument("--root", default=".", help="墨坊根")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("record", help="记一条否定（reason 必填）")
    p.add_argument("--kind", default="suggestion", choices=list(KINDS))
    p.add_argument("--claim", required=True, help="被否的那句话/那条建议")
    p.add_argument("--reason", required=True, help="为什么否掉")
    p.add_argument("--chapter", type=int)
    p.add_argument("--para-hash", dest="para_hash", default="")
    p.add_argument("--raw", default="", help="作者原话，原样保存")

    p = sub.add_parser("check", help="这条说法以前被否过吗")
    p.add_argument("--claim", required=True)
    p.add_argument("--threshold", type=float, default=0.3)

    sub.add_parser("list", help="按时间列出全部")
    sub.add_parser("prompt", help="生成可注入简报的文本块")
    sub.add_parser("stats", help="统计")

    a = ap.parse_args(argv)
    root = a.root

    if a.cmd == "record":
        try:
            e = record(root, a.kind, a.claim, a.reason,
                       chapter=a.chapter, para_hash=a.para_hash, raw=a.raw)
        except ValueError as exc:
            print("拒绝记录：%s" % exc)
            return 2
        print("已记 %s" % e["id"])
        return 0

    if a.cmd == "check":
        hits = find_repeat(root, a.claim, a.threshold)
        if hits:
            print("字面相近的历史条目 %d 条（仅供参考，不作拦截判据）：" % len(hits))
            for h in hits:
                print("  相似度 %.3f" % h["score"])
                _print_row(h["entry"])
            return 0
        near = rank(root, a.claim)
        if near and near[0]["score"] > 0.15:
            print("没到阈值 %.2f，最接近的是这段（%.3f），请自己判断：" % (a.threshold, near[0]["score"]))
            _print_row(near[0]["entry"])
        else:
            print("没被否过（阈值 %.2f）" % a.threshold)
        print("注意：改写句经常判不出来（实测 1/10），要以 prompt 注入为准。")
        return 0

    if a.cmd == "list":
        entries, broken = load(root)
        for e in entries:
            _print_row(e)
        if broken:
            print("读不了的行：%s" % "、".join(str(i) for i, _ in broken))
        return 0

    if a.cmd == "prompt":
        block = for_prompt(root)
        print(block or "（账是空的）")
        return 0

    if a.cmd == "stats":
        s = stats(root)
        print("总 %d 条 | 坏行 %d | 缺理由 %d" % (s["total"], s["broken_lines"], s["reason_missing"]))
        for k, n in sorted(s["by_kind"].items()):
            print("  %s: %d" % (KIND_LABELS.get(k, k), n))
        return 0

    return 1


if __name__ == "__main__":
    sys.exit(main())
