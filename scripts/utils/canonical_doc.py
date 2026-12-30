# -*- coding: utf-8 -*-
"""Canonical 清单（P2-1，2026-12-30）：单一真源在哪、现在是什么 hash。

## 真源是什么

正文真源是工作区 `data/chapters/{raw,checked,refined}/NN.md`（不是手工复制的
“改前/同步后/已完成”文件）。本模块**不搬运、不复制正文**，只记“当前哪一层是这一章的
成品层 + 每章 hash + 全书 hash”：

- 层优先级与 `anchor_guard.chapter_text` 同一条：refined > checked > raw；
- `data/canon/canonical.json` 是**元数据清单**（可随时重建），不是第二份正文；
- `verify(root)` 拿清单和盘上实际比：不一致就报 stale（不冒充一致）；
- 导出/归档/回执引用 `book_sha256` 即可确认“这份导出对应哪一版书”。
"""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

from utils.anchor_guard import chapter_text
from utils.file_io import read_text, write_text
from utils.word_count import count_cn_words

CANON_REL = Path("data") / "canon" / "canonical.json"


def path(root="."):
    return Path(root) / CANON_REL


def _sha(text):
    return hashlib.sha256(str(text or "").encode("utf-8")).hexdigest()


def _chapter_nums(root):
    root = Path(root)
    nums = set()
    for layer in ("refined", "checked", "raw"):
        d = root / "data" / "chapters" / layer
        if d.is_dir():
            for p in d.glob("*.md"):
                if p.stem.isdigit():
                    nums.add(int(p.stem))
    return sorted(nums)


def build_manifest(root="."):
    """现算 canonical 清单（不写盘）。"""
    rows = []
    for n in _chapter_nums(root):
        text, layer = chapter_text(root, n)
        if not str(text or "").strip():
            continue
        rows.append({
            "chapter": n,
            "layer": layer,
            "path": "data/chapters/%s/%02d.md" % (layer, n),
            "sha256": _sha(text),
            "hanzi": count_cn_words(text),
        })
    book_sha = _sha("\n".join("%s:%s" % (r["chapter"], r["sha256"]) for r in rows))
    return {
        "version": 1,
        "at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "source": "data/chapters（refined > checked > raw；只记元数据，不复制正文）",
        "book_sha256": book_sha,
        "chapters": rows,
    }


def write_manifest(root="."):
    manifest = build_manifest(root)
    p = path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    write_text(p, json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    return p, manifest


def load_manifest(root="."):
    p = path(root)
    res = {"exists": p.is_file(), "ok": True, "manifest": None, "error": ""}
    if not p.is_file():
        return res
    try:
        data = json.loads(read_text(p))
    except Exception as e:                                     # noqa: BLE001
        res.update({"ok": False, "error": "canonical.json 读不出（%s: %s）"
                    % (type(e).__name__, str(e)[:120])})
        return res
    if not isinstance(data, dict) or not isinstance(data.get("chapters"), list):
        res.update({"ok": False, "error": "canonical.json 顶层不是 {chapters: [...]}"})
        return res
    res["manifest"] = data
    return res


def verify(root="."):
    """清单 vs 盘上实际：不一致就明说 stale。"""
    loaded = load_manifest(root)
    if not loaded["exists"]:
        return {"ok": True, "active": False, "state": "not_built",
                "error": "", "changed": [], "missing": [], "extra": []}
    if not loaded["ok"]:
        return {"ok": False, "active": True, "state": "bad_manifest",
                "error": loaded["error"], "changed": [], "missing": [], "extra": []}
    saved = {int(r["chapter"]): r for r in loaded["manifest"]["chapters"]
             if isinstance(r, dict) and str(r.get("chapter", "")).isdigit()}
    cur = build_manifest(root)
    now = {r["chapter"]: r for r in cur["chapters"]}
    changed = [n for n in sorted(set(saved) & set(now))
               if saved[n].get("sha256") != now[n].get("sha256")]
    missing = [n for n in sorted(set(saved) - set(now))]
    extra = [n for n in sorted(set(now) - set(saved))]
    book_ok = saved and (cur["book_sha256"] == loaded["manifest"].get("book_sha256"))
    state = "fresh" if not (changed or missing or extra) and book_ok else "stale"
    return {"ok": True, "active": True, "state": state,
            "error": "", "changed": changed, "missing": missing,
            "extra": extra, "book_sha256_saved":
            loaded["manifest"].get("book_sha256"),
            "book_sha256_now": cur["book_sha256"],
            "saved_at": loaded["manifest"].get("at")}


def render(manifest):
    if not manifest:
        return "canonical：尚未构建（运行 nfctl canonical --build）"
    lines = ["canonical 清单（%s）" % manifest.get("at", "?"),
             "全书 hash：%s" % manifest.get("book_sha256", ""),
             "章数：%d" % len(manifest.get("chapters") or [])]
    for r in (manifest.get("chapters") or [])[:20]:
        lines.append("  第 %d 章 · %s · %d 汉字 · %s"
                     % (r["chapter"], r.get("layer"), r.get("hanzi", 0),
                        str(r.get("sha256", ""))[:12]))
    if len(manifest.get("chapters") or []) > 20:
        lines.append("  …还有 %d 章" % (len(manifest["chapters"]) - 20))
    return "\n".join(lines)
