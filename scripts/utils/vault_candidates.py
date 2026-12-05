# -*- coding: utf-8 -*-
"""存量资料 → 候选词条（2026-12-05）—— 零 token、确定性，只摊候选不写库。

## 为什么要它

`vault-plan` 能说清“哪些算资料、哪些重复、哪些打架”，但下一步仍然卡着：
作者手上是一堆散文件，不是 `setting.json`，而 `setting-export` 只认设定集。
这一层把**资料文件**变成**候选词条草稿**：一条资料 → 一条候选，带来源路径与摘录。

## 它故意“笨”

- 分类只按路径/标题/开头的关键词（角色/人物、地点/场景、势力/组织、体系/规则），
  猜不出就归“设定”——**不调模型**，因为“机器猜这文件是什么”本来就该由人纠正；
- 同名只保留最长的一份，其余记成“另见”（不合并内容：合并是作者的活）；
- 每条都带 `status: 候选` 与 `source:` ——搬进库前一眼能看出“这是没审过的”；
- 写入只走 `setting_export` 的**同一套落地口径**（Obsidian 沙盒 / 兼容 Markdown 目录），
  不新开第二条写盘路径。
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List

from utils.vault_inventory import collect

#: 路径/标题关键词 → 分类（顺序有意义：先匹配的先用）
CAT_RULES = (
    ("角色", ("角色", "人物", "character", "cast")),
    ("地点", ("地点", "场景", "location", "place")),
    ("势力", ("势力", "组织", "派系", "faction", "guild")),
    ("体系", ("体系", "规则", "设定", "世界观", "system", "rule", "lore")),
)
DEFAULT_CAT = "设定"
EXCERPT = 160


def classify(rel: str, title: str, head: str) -> str:
    """分类：**先看路径与标题**，都没有线索才看正文开头。

    为什么分两遍：正文里提到“角色/地点”是常事（一句话里就能出现三个词），
    拿它当第一依据会把整库都判成同一类 —— 路径与标题才是人放的分类意图。
    """
    for hay in (("%s %s" % (rel, title)).lower(), (head or "").lower()):
        for cat, keys in CAT_RULES:
            for k in keys:
                if k in hay:
                    return cat
    return DEFAULT_CAT


def build_candidates(root_dir) -> Dict[str, Any]:
    """资料文件 → 候选词条。只读。"""
    items = [i for i in collect(root_dir) if i.get("ok") and not i.get("meta")]
    cands: List[Dict[str, Any]] = []
    for it in items:
        rel = it.get("rel") or it.get("path")
        title = (it.get("title") or it.get("stem") or "").strip()
        head = (it.get("head") or "").strip()
        cands.append({
            "cat": classify(rel, title, head),
            "name": title,
            "source": rel,
            "chars": it.get("chars", 0),
            "excerpt": head[:EXCERPT],
        })

    # 同名同类：留最长的一份，其余记成“另见”（不合并内容）
    kept: Dict[tuple, Dict[str, Any]] = {}
    for c in cands:
        key = (c["cat"], c["name"])
        cur = kept.get(key)
        if cur is None:
            kept[key] = dict(c, also=[], sources=[c["source"]])
            continue
        if c["chars"] > cur["chars"]:
            # 后来者更长 → 它当主条，**原来那条要进“另见”**（否则就悄悄丢了来源）
            old = {"source": cur["source"], "chars": cur["chars"]}
            cur.update({k: c[k] for k in ("chars", "excerpt", "source")})
            cur["also"] = cur["also"] + [old]
        else:
            cur["also"].append({"source": c["source"], "chars": c["chars"]})
        cur["sources"].append(c["source"])
    out = sorted(kept.values(), key=lambda x: (x["cat"], -x["chars"], x["name"]))
    return {"root": str(Path(root_dir)), "files": len(items),
            "candidates": out, "by_cat": _count(out)}


def _count(rows: List[Dict[str, Any]]) -> Dict[str, int]:
    d: Dict[str, int] = {}
    for r in rows:
        d[r["cat"]] = d.get(r["cat"], 0) + 1
    return d


def render_candidate(c: Dict[str, Any], book: str = "") -> str:
    """候选条目 Markdown。`status: 候选` 是给作者看的：还没审过。"""
    head = [
        "---", "title: %s" % c["name"], "category: %s" % c["cat"],
        "status: 候选", "source: %s" % c["source"],
        "book: %s" % (book or "（未命名书）"), "---", "", "# %s" % c["name"], "",
        "- **分类**：%s（按路径/标题关键词判的，可能不准，以你为准）" % c["cat"],
        "- **来源**：%s（%d 字）" % (c["source"], c["chars"]),
    ]
    if c.get("excerpt"):
        head += ["", "> " + c["excerpt"].replace("\n", " ")]
    if c.get("also"):
        head += ["", "另见（同名同类的其它文件，内容未合并）："]
        head += ["- %s（%d 字）" % (a["source"], a["chars"]) for a in c["also"]]
    return "\n".join(head) + "\n"


def write_candidates(root_dir, target: Dict[str, Any], dry_run: bool = True,
                     book: str = "", batch_size: int = 0) -> Dict[str, Any]:
    """把候选写到 target（`setting_export.resolve_target` 的结果）。

    `batch_size > 0` 时按批次分目录（`批次-01/`），并把这些行并进台账（`候选清单.json`）
    —— 台账跟文件同生共死，清掉目录就一起没，不留“幽灵待审”。
    """
    built = build_candidates(root_dir)
    written: List[Dict[str, str]] = []
    if not target.get("ok"):
        return {"built": built, "written": written, "error": target.get("error", "")}
    base = Path(target["dir"])
    size = max(0, int(batch_size or 0))
    batch_rows: Dict[str, List[Dict[str, str]]] = {}
    for n, c in enumerate(built["candidates"]):
        bdir = base
        bid = ""
        if size:
            bid = "批次-%02d" % (n // size + 1)
            bdir = base / bid
        fn = "候选·%s·%s.md" % (c["cat"], re.sub(r"[\\/:*?\"<>|\n\r\t]+", "_", c["name"]))
        p = bdir / fn
        written.append({"cat": c["cat"], "name": c["name"], "source": c["source"],
                        "path": str(p), "batch": bid})
        batch_rows.setdefault(bid, []).append(
            {"cat": c["cat"], "name": c["name"], "source": c["source"], "file": str(p)})
        if dry_run:
            continue
        bdir.mkdir(parents=True, exist_ok=True)
        if p.exists():
            try:
                p.with_suffix(".md.bak").write_bytes(p.read_bytes())
            except OSError:
                pass
        p.write_text(render_candidate(c, book=book), encoding="utf-8", newline="\n")

    ledger = {}
    if size and not dry_run:
        from utils.vault_review import merge_batch
        for bid, rows in batch_rows.items():
            ledger[bid] = merge_batch(base, bid, rows, dry_run=False)
    return {"built": built, "written": written, "dry_run": bool(dry_run),
            "batch_size": size, "ledger": ledger}


def format_report(res: Dict[str, Any]) -> str:
    built = res.get("built") or {}
    rows = built.get("candidates") or []
    out = ["存量资料 → 候选词条：%s" % built.get("root", ""),
           "  资料 %d 个文件 → 候选 %d 条（%s）"
           % (built.get("files", 0), len(rows),
              "、".join("%s %d" % (k, v) for k, v in sorted((built.get("by_cat") or {}).items()))
              or "无")]
    for c in rows[:14]:
        extra = ("（另见 %d 份）" % len(c["also"])) if c.get("also") else ""
        out.append("    · [%s] %s ← %s%s" % (c["cat"], c["name"], c["source"], extra))
    if len(rows) > 14:
        out.append("    … 另有 %d 条" % (len(rows) - 14))
    if res.get("error"):
        out.append("  ⚠ 不能写：%s" % res["error"])
    elif res.get("dry_run"):
        out.append("  （dry-run：只列不写；加 --write 才落到目录里）")
    else:
        out.append("  已写 %d 个候选文件（status: 候选，搬进库前请自己过一遍）"
                   % len(res.get("written") or []))
        led = res.get("ledger") or {}
        if led:
            out.append("  台账：%d 批 · 待审 %d 条"
                       % (len(led), sum(int(v.get("added", 0)) for v in led.values())))
    return "\n".join(out)
