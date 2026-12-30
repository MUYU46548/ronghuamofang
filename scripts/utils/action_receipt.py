# -*- coding: utf-8 -*-
"""统一动作回执（P2-1，2026-12-30）：每个写动作都留时间/hash/Δ/闸门/操作者。

## 为什么还要一层统一回执

本书已经有很多专用回执：导出回执（`utils.export_check`）、改稿回执
（`utils.rewrite_audit`）、锚点回执（`utils.anchor_actions`）、导入变更账
（`data/canon/imports/`）、来源账（`utils.provenance`）。它们各自回答一个领域的问题，
但作者问“我这一轮到底做了什么”时需要**一处按时间排的行动账**。

本模块只记**动作事实**，不复制正文、不替代专用回执：

    {"id","at","action","operator","target",
     "before":{"sha256","hanzi","paragraphs"},
     "after":{"sha256","hanzi","paragraphs"},
     "delta":{"hanzi","paragraphs","chars"},
     "gate":{"ok","errors","warnings"},"meta":{...},
     "canonical":{"book_sha256","at"}}

落盘：`data/state/action_receipts/<id>.json` + `latest.json`（最近一份）。
零 token、确定性；写失败不能阻断主业务（调用方各自 try/except）。
"""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

from utils.file_io import read_text, write_text
from utils.prose_metrics import paragraphs, strip_body
from utils.word_count import count_cn_words

RECEIPTS_REL = Path("data") / "state" / "action_receipts"
LATEST_REL = RECEIPTS_REL / "latest.json"


def _sha(text):
    return hashlib.sha256(str(text or "").encode("utf-8")).hexdigest()


def _stat_text(text):
    body = strip_body(text or "")
    return {
        "sha256": _sha(text or ""),
        "hanzi": count_cn_words(body),
        "paragraphs": len(paragraphs(text or "")),
    }


def _rel(root, target):
    t = str(target or "")
    try:
        return Path(t).resolve().relative_to(Path(root).resolve()).as_posix()
    except Exception:                                          # noqa: BLE001
        return t


def record(root=".", action="", operator="", target="",
           before=None, after=None, delta=None, gate=None, meta=None):
    """写一条统一动作回执；返回 {id, path, receipt}。"""
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    rid = "act-%s-%s" % (time.strftime("%Y%m%d_%H%M%S"),
                         hashlib.sha256(
                             ("%s|%s|%s|%s" % (action, now, target, time.time_ns()))
                             .encode("utf-8")).hexdigest()[:8])
    receipt = {
        "version": 1,
        "id": rid,
        "at": now,
        "action": str(action or ""),
        "operator": str(operator or ""),
        "target": _rel(root, target) if target else "",
        "before": before or {},
        "after": after or {},
        "delta": delta or {},
        "gate": gate or {"ok": None, "errors": [], "warnings": []},
        "meta": meta or {},
    }
    # 当前 canonical 快照（若已构建/存在；失败不影响回执）
    try:
        from utils import canonical_doc as _cd
        loaded = _cd.load_manifest(root)
        if loaded.get("exists") and loaded.get("ok"):
            m = loaded.get("manifest") or {}
            receipt["canonical"] = {
                "book_sha256": m.get("book_sha256") or "",
                "at": m.get("at") or "",
            }
    except Exception:                                          # noqa: BLE001
        pass
    d = Path(root) / RECEIPTS_REL
    d.mkdir(parents=True, exist_ok=True)
    p = d / ("%s.json" % rid)
    text = json.dumps(receipt, ensure_ascii=False, indent=2) + "\n"
    write_text(p, text)
    write_text(Path(root) / LATEST_REL, text)
    return {"id": rid, "path": str(p), "receipt": receipt}


def record_file_change(root=".", action="", target="", before_text="",
                       after_text="", gate=None, operator="", meta=None):
    """记录一次文本改写：前后 hash/汉字/段数 + Δ + 闸门状态。"""
    b, a = _stat_text(before_text), _stat_text(after_text)
    delta = {
        "hanzi": (a["hanzi"] - b["hanzi"]),
        "paragraphs": (a["paragraphs"] - b["paragraphs"]),
        "chars": (len(str(after_text or "")) - len(str(before_text or ""))),
    }
    return record(root, action=action, operator=operator, target=target,
                  before=b, after=a, delta=delta, gate=gate, meta=meta)


def record_export(root=".", book="", docx_path="", md_text="",
                  gate=None, operator="管线 stage7", meta=None):
    """记录一次导出：docx hash + md hash + 闸门状态；PDF 页数只在本机另存时才有。"""
    p = Path(docx_path)
    docx_after = {"sha256": "", "bytes": 0}
    if p.is_file():
        docx_after = {"sha256": hashlib.sha256(p.read_bytes()).hexdigest(),
                      "bytes": p.stat().st_size}
    md_stat = _stat_text(md_text or "") if md_text is not None else {}
    m = dict(meta or {})
    m.update({"book": book, "docx": p.name if p else "",
              "md": md_stat, "pdf_pages": None,
              "pdf_note": "墨坊不直接导出 PDF；需要 PDF 在 Word 里另存"})
    return record(root, action="export_word", operator=operator,
                  target=str(p), after=docx_after, gate=gate, meta=m)


def list_receipts(root=".", limit=20):
    d = Path(root) / RECEIPTS_REL
    if not d.is_dir():
        return {"ok": True, "exists": False, "receipts": [], "error": ""}
    files = sorted([f for f in d.glob("act-*.json") if f.is_file()],
                   key=lambda f: f.stat().st_mtime, reverse=True)[:limit]
    rows = []
    for f in files:
        try:
            rows.append(json.loads(read_text(f)))
        except Exception:                                      # noqa: BLE001
            rows.append({"id": f.stem, "bad": True, "error": "回执 JSON 读不出"})
    return {"ok": True, "exists": True, "receipts": rows, "error": ""}


def render(rows):
    if not rows:
        return "动作回执：暂无（还没有记录）"
    lines = ["动作回执（最近 %d 条）" % len(rows)]
    for r in rows:
        if r.get("bad"):
            lines.append("  [坏回执] %s" % r.get("id"))
            continue
        d = r.get("delta") or {}
        g = r.get("gate") or {}
        lines.append(
            "  %s · %s · %s · 汉字 %+d / 段 %+d · 闸门 %s"
            % (r.get("at"), r.get("action"), r.get("operator") or "?",
               int(d.get("hanzi") or 0), int(d.get("paragraphs") or 0),
               "通过" if g.get("ok") is True else (
                   "未通过" if g.get("ok") is False else "未记")))
        if r.get("target"):
            lines.append("      目标：%s" % r["target"])
    return "\n".join(lines)
