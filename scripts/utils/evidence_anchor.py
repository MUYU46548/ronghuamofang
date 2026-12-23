# -*- coding: utf-8 -*-
"""证据锚定（2026-12-22）：让一条记录能对回“哪一版正文的哪一句话”。

## 做什么

- **版本不可变**：把锚定时的正文原样存进 `data/state/evidence_revisions/` 的
  不可变快照里；`revision_id` 唯一、`version` 每章从 1 递增、`content_hash` 是
  UTF-8 正文的 SHA-256。同一章同一内容重复锚定会复用同一版，不重复造版本。
- **引文按字符定位**：`start` 是 Python 字符串下标（从 0 起；一个表情符号算一个
  字符），`quote` 逐字保留空白/换行；`text[start:start+len(quote)] == quote` 必须成立。
- **改了正文不会悄悄改记录**：正文变化后，旧记录仍是原值；`verify_anchor` 只报
  `needs_review`，不自动回写、不自动作废。
- **只读**：本模块不调模型；除 `ensure_revision()` 外不写任何文件。

## 数据

    data/state/evidence_revisions/index.json
    data/state/evidence_revisions/rev-ch01-0001.md   # 不可变正文快照

记录里的锚点字段固定为：
    chapter_id / version / revision_id / start / quote / content_hash

作废语义由调用方（如 `utils/foreshadow.py` 的人工证据）另存 `evidence_void`：
作废必须写原因，且不改动锚点/引文本身。

边界：本模块只负责“这条引文在本版正文里是否还成立”；不判断记录内容对不对，
不判断引文是否支撑得了结论。行为参考公开的 AI_NovelGenerator 做法（AGPL-3.0），
本实现为独立编写、未复制其源码或用其依赖；见 THIRD-PARTY.md 与 docs 评估报告。
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional

from utils.file_io import read_text, write_text

REVISIONS_REL = "data/state/evidence_revisions"
INDEX_REL = REVISIONS_REL + "/index.json"
CHAPTER_LAYERS = ("refined", "checked", "raw")
MAX_QUOTE_CHARS = 10000
ANCHOR_FIELDS = ("chapter_id", "version", "revision_id", "start", "quote", "content_hash")


class EvidenceError(ValueError):
    """证据锚定失败（位置不对、引文找不到、版本缺失等）。"""


def _sha256_text(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def sha256_text(text: str) -> str:
    """公开的 UTF-8 文本指纹（与锚点 content_hash 同源）。"""
    return _sha256_text(text)


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


def _rel(root: Path, p: Path) -> str:
    try:
        return p.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return p.resolve().as_posix()


def _load_index(root: Path) -> Dict[str, Any]:
    p = root / INDEX_REL
    if not p.exists():
        return {"version": 1, "revisions": []}
    try:
        data = json.loads(read_text(p))
    except (OSError, ValueError):
        return {"version": 1, "revisions": []}
    if not isinstance(data, dict) or not isinstance(data.get("revisions"), list):
        return {"version": 1, "revisions": []}
    return data


def _save_index(root: Path, data: Dict[str, Any]) -> None:
    p = root / INDEX_REL
    p.parent.mkdir(parents=True, exist_ok=True)
    write_text(p, json.dumps(data, ensure_ascii=False, indent=2))


def chapter_no_of(chapter_id: Any) -> Optional[int]:
    """从 `ch03` / `3` / 3 解析章号；拿不到返回 None。"""
    if isinstance(chapter_id, int):
        return chapter_id if chapter_id > 0 else None
    s = str(chapter_id or "").strip()
    if s.isdigit():
        n = int(s)
        return n if n > 0 else None
    if s.lower().startswith("ch") and s[2:].isdigit():
        n = int(s[2:])
        return n if n > 0 else None
    return None


def chapter_path(root: Path, chapter: int, layer: str) -> Path:
    return Path(root) / "data" / "chapters" / layer / ("%02d.md" % int(chapter))


def current_chapter(root: str | Path, chapter: int) -> Optional[Dict[str, Any]]:
    """当前章取 refined > checked > raw 的第一层。没有正文返回 None。"""
    rootp = Path(root)
    for layer in CHAPTER_LAYERS:
        p = chapter_path(rootp, chapter, layer)
        if p.exists():
            try:
                text = read_text(p)
            except (OSError, UnicodeError):
                continue
            return {"chapter": int(chapter), "layer": layer, "path": _rel(rootp, p),
                    "text": text, "content_hash": _sha256_text(text)}
    return None


def ensure_revision(root: str | Path, chapter: int, text: str,
                    layer: str = "") -> Dict[str, Any]:
    """给正文建/取一个不可变版本。同一章同内容复用已有版本。"""
    n = int(chapter)
    if n <= 0:
        raise EvidenceError("章号必须是从 1 开始的整数")
    if not isinstance(text, str):
        raise EvidenceError("正文必须是字符串")
    rootp = Path(root).resolve()
    content_hash = _sha256_text(text)
    index = _load_index(rootp)
    revisions = index.setdefault("revisions", [])
    for entry in revisions:
        if (isinstance(entry, dict) and entry.get("chapter_no") == n
                and entry.get("content_hash") == content_hash):
            return dict(entry)
    used_versions = []
    for entry in revisions:
        if not isinstance(entry, dict) or entry.get("chapter_no") != n:
            continue
        try:
            used_versions.append(int(entry.get("version") or 0))
        except (TypeError, ValueError):
            continue
    version = (max(used_versions) + 1) if used_versions else 1
    revision_id = "rev-ch%02d-%04d" % (n, version)
    rel = "%s/%s.md" % (REVISIONS_REL, revision_id)
    write_text(rootp / rel, text)
    entry = {
        "revision_id": revision_id,
        "chapter_id": "ch%02d" % n,
        "chapter_no": n,
        "version": version,
        "content_hash": content_hash,
        "layer": str(layer or ""),
        "path": rel,
        "created_at": _now(),
    }
    revisions.append(entry)
    _save_index(rootp, index)
    return dict(entry)


def get_revision(root: str | Path, revision_id: str) -> Optional[Dict[str, Any]]:
    index = _load_index(Path(root).resolve())
    for entry in index.get("revisions") or []:
        if isinstance(entry, dict) and entry.get("revision_id") == revision_id:
            return dict(entry)
    return None


def read_revision(root: str | Path, revision_id: str) -> Optional[str]:
    entry = get_revision(root, revision_id)
    if not entry:
        return None
    p = Path(root) / str(entry.get("path") or "")
    if not p.is_file():
        return None
    try:
        return read_text(p)
    except (OSError, UnicodeError):
        return None


def make_anchor(root: str | Path, chapter: int, quote: str, *,
                text: Optional[str] = None, layer: str = "",
                start: Optional[int] = None) -> Dict[str, Any]:
    """把一条引文钉到某版正文。找不到/位置不符直接抛 EvidenceError。

    `text` 不给时取当前章最高层（refined > checked > raw）。
    `start` 不给时从 0 起找第一处逐字匹配（保留全部空白与换行）。
    """
    n = int(chapter)
    if n <= 0:
        raise EvidenceError("章号必须是从 1 开始的整数")
    if not isinstance(quote, str) or quote == "":
        raise EvidenceError("引文不能为空（空着就保持未核对，不冒充已核对）")
    if len(quote) > MAX_QUOTE_CHARS:
        raise EvidenceError("引文太长了（上限 %d 字）" % MAX_QUOTE_CHARS)
    if text is None:
        cur = current_chapter(root, n)
        if cur is None:
            raise EvidenceError("第 %d 章没有正文，无法锚定引文" % n)
        text = cur["text"]
        layer = layer or cur["layer"]
    content_hash = _sha256_text(text)
    if start is None:
        pos = text.find(quote)
        if pos < 0:
            raise EvidenceError("引文在当前章正文里找不到（一个字都不能差）")
        start = pos
    else:
        try:
            start = int(start)
        except (TypeError, ValueError):
            raise EvidenceError("引文起始位置必须是整数")
        if start < 0 or start + len(quote) > len(text) or text[start:start + len(quote)] != quote:
            raise EvidenceError("引文起始位置与正文对不上（quote 必须逐字等于那一区间）")
    rev = ensure_revision(root, n, text, layer=layer)
    return {
        "chapter_id": rev["chapter_id"],
        "version": rev["version"],
        "revision_id": rev["revision_id"],
        "start": int(start),
        "quote": quote,
        "content_hash": content_hash,
    }


def anchor_ok_fields(anchor: Any) -> bool:
    if not isinstance(anchor, dict):
        return False
    if not all(k in anchor for k in ANCHOR_FIELDS):
        return False
    return (chapter_no_of(anchor.get("chapter_id")) is not None
            and isinstance(anchor.get("version"), int)
            and isinstance(anchor.get("start"), int)
            and isinstance(anchor.get("quote"), str)
            and isinstance(anchor.get("revision_id"), str)
            and isinstance(anchor.get("content_hash"), str))


def verify_anchor(anchor: Any, root: str | Path, *,
                  current_text: Optional[str] = None) -> Dict[str, Any]:
    """只读复核：引文是否仍在那一版、正文是否已变。

    返回 {ok, status, quote_ok, needs_review, current_hash, reason}。
    `status`：ok（仍在当前正文）／needs_review（原版引文仍对，但当前正文变了）／
    invalid（锚点坏了或引文在那一版里对不上）。
    """
    if not anchor_ok_fields(anchor):
        return {"ok": False, "status": "invalid", "quote_ok": False,
                "needs_review": False, "current_hash": None,
                "reason": "锚点字段不完整"}
    rev_text = read_revision(root, str(anchor.get("revision_id") or ""))
    if rev_text is None:
        return {"ok": False, "status": "invalid", "quote_ok": False,
                "needs_review": False, "current_hash": None,
                "reason": "锚定的版本快照不存在"}
    if _sha256_text(rev_text) != str(anchor.get("content_hash") or ""):
        return {"ok": False, "status": "invalid", "quote_ok": False,
                "needs_review": False, "current_hash": None,
                "reason": "版本快照的指纹与锚点不一致"}
    quote = str(anchor.get("quote") or "")
    start = int(anchor.get("start") or 0)
    quote_ok = start >= 0 and start + len(quote) <= len(rev_text) and \
        rev_text[start:start + len(quote)] == quote
    if not quote_ok:
        return {"ok": False, "status": "invalid", "quote_ok": False,
                "needs_review": False, "current_hash": None,
                "reason": "引文与该版本正文的起始位置对不上"}
    n = chapter_no_of(anchor.get("chapter_id"))
    if current_text is not None:
        current_hash = _sha256_text(current_text)
    else:
        cur = current_chapter(root, n) if n else None
        current_hash = cur["content_hash"] if cur else None
    if current_hash is None:
        return {"ok": True, "status": "needs_review", "quote_ok": True,
                "needs_review": True, "current_hash": None,
                "reason": "当前章正文不存在或读不到，无法确认是否仍是这一版"}
    if current_hash != anchor.get("content_hash"):
        return {"ok": True, "status": "needs_review", "quote_ok": True,
                "needs_review": True, "current_hash": current_hash,
                "reason": "正文已经变化；旧记录保留原引文，需复核"}
    return {"ok": True, "status": "ok", "quote_ok": True,
            "needs_review": False, "current_hash": current_hash,
            "reason": ""}
