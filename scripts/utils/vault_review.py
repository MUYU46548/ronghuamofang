# -*- coding: utf-8 -*-
"""候选审核台账（2026-12-05）—— 分批、状态、可回溯。

## 为什么需要它

`vault-candidates --write` 现在是一次全量导出：作者面对几百个文件，不知道
“哪批先看、哪些看过了、哪些否掉了”。没有台账，整理就又回到“永远整理不完”。

## 台账放哪

放在**导出目录**里（`候选清单.json`），跟候选文件同生共死：
沙盒被清掉，台账一起没 —— 这是对的，它只描述那批文件。
`data/` 里不放：换书/清空书会把 data 归档，台账跟着消失就成了假账。

## 状态机（只三态，不多造）

`待审` → `已通过` / `已驳回`；允许改回（作者改主意是常事），每次改动留 `at`。
不记录“谁改的”：这台机器上只有作者会点（Agent 走 GUI 双因子也进不来写侧）。

## 幂等

同一条（来源路径 + 名称）重复导出不会新增行，只刷新 `file` 与 `at` ——
否则每导一次就多一批“待审”，台账自己先烂掉。
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

MANIFEST_NAME = "候选清单.json"
STATUSES = ("待审", "已通过", "已驳回")


def manifest_path(target_dir) -> Path:
    return Path(target_dir) / MANIFEST_NAME


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def load(target_dir) -> Dict[str, Any]:
    p = manifest_path(target_dir)
    if not p.is_file():
        return {"version": 1, "items": [], "batches": []}
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(d, dict):
            return {"version": 1, "items": [], "batches": []}
    except Exception:                                          # noqa: BLE001
        return {"version": 1, "items": [], "batches": []}
    d.setdefault("version", 1)
    d.setdefault("items", [])
    d.setdefault("batches", [])
    return d


def save(target_dir, data: Dict[str, Any]) -> bool:
    p = manifest_path(target_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    try:
        if p.is_file():
            p.with_suffix(".json.bak").write_bytes(p.read_bytes())
        p.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                     encoding="utf-8", newline="\n")
        return True
    except OSError:
        return False


def _key(it: Dict[str, Any]) -> str:
    return "%s|%s" % (it.get("cat") or "", it.get("name") or "")


def merge_batch(target_dir, batch_id: str, items: List[Dict[str, Any]],
                dry_run: bool = True) -> Dict[str, Any]:
    """把一批候选并进台账。同 key 的行不新增（只刷新文件与时间）。"""
    data = load(target_dir)
    idx = {_key(i): i for i in data["items"]}
    added, refreshed = 0, 0
    now = _now()
    for it in items:
        k = _key(it)
        row = {
            "cat": it.get("cat") or "", "name": it.get("name") or "",
            "source": it.get("source") or "", "file": it.get("file") or "",
            "batch": batch_id, "at": now,
        }
        if k in idx:
            cur = idx[k]
            cur.update({"file": row["file"], "source": row["source"], "batch": batch_id})
            refreshed += 1
            continue
        row["status"] = "待审"
        data["items"].append(row)
        idx[k] = row
        added += 1
    if not any(b.get("id") == batch_id for b in data["batches"]):
        data["batches"].append({"id": batch_id, "at": now, "count": len(items)})
    if not dry_run:
        save(target_dir, data)
    return {"added": added, "refreshed": refreshed, "total": len(data["items"]),
            "dry_run": bool(dry_run)}


def set_status(target_dir, name: str, status: str,
               batch: Optional[str] = None) -> Dict[str, Any]:
    """改一条的状态。name 可以是名称，也可以是来源路径（唯一命中即可）。"""
    if status not in STATUSES:
        return {"ok": False, "error": "状态只认：%s" % " / ".join(STATUSES)}
    data = load(target_dir)
    hits = [i for i in data["items"]
            if (i.get("name") == name or i.get("source") == name or i.get("file") == name)
            and (not batch or i.get("batch") == batch)]
    if not hits:
        return {"ok": False, "error": "台账里没有这一条：%s" % name}
    if len(hits) > 1:
        return {"ok": False, "error": "命中 %d 条，请用来源路径精确定位" % len(hits),
                "hits": [i.get("source") for i in hits][:6]}
    hits[0]["status"] = status
    hits[0]["at"] = _now()
    ok = save(target_dir, data)
    return {"ok": ok, "item": hits[0], "error": "" if ok else "台账写不进去（磁盘？）"}


def summary(data: Optional[Dict[str, Any]] = None, target_dir=".") -> Dict[str, Any]:
    d = data if data is not None else load(target_dir)
    counts = {s: 0 for s in STATUSES}
    for i in d.get("items") or []:
        s = i.get("status") or "待审"
        counts[s] = counts.get(s, 0) + 1
    return {"total": len(d.get("items") or []), "by_status": counts,
            "batches": d.get("batches") or [], "items": d.get("items") or []}


def format_report(s: Dict[str, Any]) -> str:
    c = s.get("by_status") or {}
    out = ["候选审核台账：共 %d 条 · 待审 %d / 已通过 %d / 已驳回 %d"
           % (s.get("total", 0), c.get("待审", 0), c.get("已通过", 0), c.get("已驳回", 0))]
    for b in (s.get("batches") or [])[:6]:
        out.append("  · %s（%d 条，%s）" % (b.get("id"), b.get("count", 0), b.get("at", "")))
    for i in (s.get("items") or [])[:12]:
        out.append("    [%s] %s ← %s" % (i.get("status"), i.get("name"), i.get("source")))
    if len(s.get("items") or []) > 12:
        out.append("    … 另有 %d 条" % (len(s["items"]) - 12))
    if not s.get("total"):
        out.append("  （台账是空的：先导出过候选才会有）")
    return "\n".join(out)
