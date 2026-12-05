# -*- coding: utf-8 -*-
"""存量库盘点（2026-12-05）—— 只读清单：哪些算资料、哪些重复、哪些互相冲突。

## 为什么要它

作者原话：“现在 Obsidian 还漏一堆资料，而且大概率永远找不回来永远整理不完。”
墨坊原来只会“扫一遍库当上下文读”，没人告诉他库里**哪些是资料、哪些是重复、哪些
说法互相打架**。分不清这三类，整理就永远开始不了 —— 这条只出清单，不动任何文件。

## 三条口径（都由代码判，不靠感觉）

1. **资料 vs 元文件**：`README` / `index` / `目录` / `MOC` / `模板` 这类，或正文短到
   没有内容（< 80 字）→ 元文件；其余 → 资料。
2. **重复**：规范化之后（去空白、去行尾、统一大小写无关的标点归一）**内容完全相同** →
   同一组。只认“真的一模一样”，不做相似度（误合并比不合并更糟）。
3. **冲突**：**同名条目**（文件名主干相同 / 首个标题相同）但正文不同 → 摊成一对，
   逐条给出两个文件与各自的差别点（行数不同 / 长度差 / 前 40 字），**不裁决谁对**。

## 边界（如实声明）

- 只读：本模块**不写任何文件**，一个字节都不动；导出是 `setting_export` 的事。
- 只查 `.md`：其他格式（.docx/.pdf）不在这里，硬塞会给出“读了但没读全”的假象。
- 不判“哪份更对”：冲突只摊开，选哪个是作者的活（D5 同款口径）。
"""

from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path
from typing import Any, Dict, List

META_NAMES = ("readme", "index", "目录", "moc", "模板", "template", "说明", "changelog")
SKIP_DIRS = {".git", ".obsidian", ".trash", "_trash", "node_modules", "__pycache__",
             "rhmf-sandbox", ".rhmf-sandbox"}
MIN_CONTENT = 80


def _norm(text: str) -> str:
    """规范化：只为判“是不是同一份”，不改原文。"""
    t = text.replace("\r\n", "\n").replace("\r", "\n")
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r"\n{2,}", "\n", t)
    return t.strip()


def _title(text: str, stem: str) -> str:
    m = re.search(r"(?m)^#\s+(.+?)\s*$", text)
    return (m.group(1).strip() if m else stem).strip()


def _is_meta(p: Path, text: str) -> bool:
    stem = p.stem.lower()
    if any(k in stem for k in META_NAMES):
        return True
    return len(_norm(text)) < MIN_CONTENT


def collect(root_dir) -> List[Dict[str, Any]]:
    """遍历目录，返回每个文件的最小事实（不读第二遍）。"""
    base = Path(root_dir)
    items: List[Dict[str, Any]] = []
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for fn in filenames:
            if not fn.lower().endswith(".md"):
                continue
            p = Path(dirpath) / fn
            try:
                # utf-8-sig：Windows 记事本 / PowerShell 写的文件常带 BOM。
                # 带 BOM 时首字符是 U+FEFF，`^# 标题` 匹配不上 → 标题退回文件名，
                # 于是“同一份东西”被判成两个不同条目（2026-12-05 截图时当场看到）。
                text = p.read_text(encoding="utf-8-sig", errors="replace")
            except OSError as e:
                items.append({"path": str(p), "ok": False, "error": str(e)[:120]})
                continue
            norm = _norm(text)
            items.append({
                "path": str(p),
                "rel": str(p.relative_to(base)) if str(p).startswith(str(base)) else str(p),
                "ok": True,
                "meta": _is_meta(p, text),
                "title": _title(text, p.stem),
                "stem": p.stem,
                "chars": len(norm),
                "lines": norm.count("\n") + 1 if norm else 0,
                "sha": hashlib.sha256(norm.encode("utf-8")).hexdigest() if norm else "",
                "head": norm[:40],
            })
    return items


def plan(root_dir) -> Dict[str, Any]:
    """出清单：资料 / 元文件 / 重复 / 冲突。**只读。**"""
    all_items = collect(root_dir)
    items = [i for i in all_items if i.get("ok")]
    bad = [{"path": i["path"], "error": i["error"]} for i in all_items if not i.get("ok")]
    docs = [i for i in items if not i.get("meta")]
    metas = [i for i in items if i.get("meta")]

    by_sha: Dict[str, List[Dict[str, Any]]] = {}
    for d in docs:
        if d["sha"]:
            by_sha.setdefault(d["sha"], []).append(d)
    dup_groups = [g for g in by_sha.values() if len(g) > 1]

    # 同名（标题或文件名主干）但内容不同 → 冲突候选；内容相同的已在“重复”里报过
    by_name: Dict[str, List[Dict[str, Any]]] = {}
    for d in docs:
        key = (d.get("title") or d.get("stem") or "").strip()
        if key:
            by_name.setdefault(key, []).append(d)
    conflicts = []
    for name, group in sorted(by_name.items()):
        if len(group) < 2:
            continue
        shas = {g["sha"] for g in group}
        if len(shas) < 2:
            continue
        conflicts.append({
            "name": name,
            "files": [{
                "path": g["rel"], "chars": g["chars"], "lines": g["lines"],
                "head": g["head"],
            } for g in group],
        })

    return {
        "root": str(Path(root_dir)),
        "total_md": len(items),
        "docs": len(docs),
        "meta": len(metas),
        "meta_files": [m["rel"] for m in metas][:20],
        "duplicates": [{
            "sha": g[0]["sha"][:12], "files": [x["rel"] for x in g], "chars": g[0]["chars"],
        } for g in dup_groups],
        "conflicts": conflicts,
        "errors": bad,
    }


def format_report(d: Dict[str, Any]) -> str:
    out = ["存量库盘点：%s" % d.get("root"),
           "  .md 文件 %d 个 · 资料 %d · 元文件 %d"
           % (d.get("total_md", 0), d.get("docs", 0), d.get("meta", 0))]
    if d.get("meta_files"):
        out.append("  元文件（不当资料看）：" + "、".join(d["meta_files"][:6])
                   + ("…" if len(d["meta_files"]) > 6 else ""))
    dups = d.get("duplicates") or []
    out.append("  完全重复 %d 组" % len(dups))
    for g in dups[:8]:
        out.append("    · %d 份 · %d 字 · %s" % (len(g["files"]), g["chars"],
                                                " / ".join(g["files"][:4])))
    conf = d.get("conflicts") or []
    out.append("  同名不同内容（冲突候选）%d 组" % len(conf))
    for c in conf[:8]:
        out.append("    · “%s”" % c["name"])
        for f in c["files"][:4]:
            out.append("        %s（%d 字 / %d 行）%s…"
                       % (f["path"], f["chars"], f["lines"], f["head"][:24]))
    if not dups and not conf:
        out.append("  （没有重复，也没有同名冲突）")
    out.append("  只读清单：没有写任何文件；要导出候选请用 setting-export。")
    return "\n".join(out)
