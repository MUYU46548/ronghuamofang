# -*- coding: utf-8 -*-
"""章后记录（2026-12-22，12-13 报告卡 3）。

## 做什么

每章写完后，作者可以确认三类记录；每条都带卡 1 的六项证据锚点（当前章正文逐字命中）：

1. **事件**：`title`、`content`、`evidence`、`related_entities`
2. **章报告**：`summary`、`issues`（最多 50 条）、`evidence`、`related_entities`、
   `report_version`（同一章从 1 递增）、`previous_report_id`（指向上一版报告）
3. **状态变化**：`kind`（mental / ownership / relationship）、`subject_id`、`object_id`、
   `from`、`to`、`evidence`

相关实体只接受当前实体注册表里的**带类型编号**（`character:c001`、`location:...`）；
裸名字、旧编号、别类编号一律拒绝。状态变化的三类约束：

- `mental`：`subject_id` 必须是角色；`from`/`to` 是心理状态文字；
- `relationship`：`subject_id` 与 `object_id` 必须是两个不同角色；`from`/`to` 是关系状态文字；
- `ownership`：`subject_id` 必须是物品；`from`/`to` 是原归属 / 新归属的角色或势力编号
  （空串表示无主），两者必须不同。

## 作者确认与不可改

- 每个写函数都必须显式传 `confirmed=True`；唯一调用它是 HTTP 域模块里先过了
  `_gui_only`（来源头 + 主进程签发 token）的作者保存入口。没有模型调用，也没有
  “模型输出直接写入”的入口。
- 记录保存后不可改标题/正文/实体/证据；要撤销只能 `void_record()` 写原因，
  它只给原记录加 `voided: {reason, at}`，不改原字段（卡 1 同一条纪律）。
- 同一章的新报告是**新记录**，旧报告保留；版本号和上一版编号由服务端按保存顺序生成，
  不接受客户端自带。

## 数据

    data/state/chapter_records.json
    {
      "schema": 1,
      "chapters": {
        "1": {
          "events": [],
          "reports": [],
          "state_changes": []
        }
      }
    }

读视图给每条记录补：
`evidence_review`（卡 1 `verify_anchor` 的结果）、`needs_review`（正文变了或锚点坏了）、
`is_voided`。作废记录不算待复核。另有 `chapter_summary()` / `list_chapters()` 汇总。

## 边界

- 纯标准库，零模型调用；除写函数/作废外不写盘。
- 不迁移旧数据，不自动从模型建议生成记录；旧知识库/OUTLINE 不在此文件里。
- 记录只认当前设定集枚举出的实体；设定集还没有 → 有实体的记录拒绝（不猜编号）。
- 行为参考公开的 AI_NovelGenerator 做法（AGPL-3.0），本实现独立编写，未复制其源码/
  提示词/素材，未列为依赖；见 THIRD-PARTY.md 与 docs 评估报告。
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from utils import entity_registry as er
from utils import evidence_anchor as ea
from utils.file_io import read_text, write_text

RECORDS_REL = "data/state/chapter_records.json"
MAX_ISSUES = 50
STATE_KINDS = ("mental", "ownership", "relationship")
STATE_KIND_LABELS = {
    "mental": "人物心理状态",
    "ownership": "物品归属",
    "relationship": "人物关系状态",
}

_STATE_KIND_ALIASES = {
    "mental": "mental", "mental_state": "mental", "psychology": "mental",
    "psychological": "mental", "心理": "mental", "心理状态": "mental",
    "人物心理": "mental", "人物心理状态": "mental",
    "ownership": "ownership", "item_ownership": "ownership",
    "物品归属": "ownership", "物品所属": "ownership",
    "relationship": "relationship", "relationship_state": "relationship",
    "关系": "relationship", "关系状态": "relationship",
    "人物关系": "relationship", "人物关系状态": "relationship",
}
_ID_RE = re.compile(r"^(ev|rp|sc)-(\d+)$")


class RecordError(ValueError):
    """章后记录输入或数据格式不合法。"""


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


def records_path(root: str | Path = ".") -> Path:
    return Path(root) / RECORDS_REL


def _empty_state() -> Dict[str, Any]:
    return {"schema": 1, "chapters": {}}


def _load(root: str | Path) -> Dict[str, Any]:
    p = records_path(root)
    if not p.exists():
        return _empty_state()
    try:
        data = json.loads(read_text(p))
    except (OSError, ValueError, UnicodeError) as e:
        raise RecordError("章后记录读不出来（%s）；没有覆盖原文件" % str(e)[:160])
    if not isinstance(data, dict):
        raise RecordError("章后记录格式不对（顶层不是对象）；没有覆盖原文件")
    chapters = data.get("chapters")
    if chapters is None:
        data["chapters"] = {}
        chapters = data["chapters"]
    if not isinstance(chapters, dict):
        raise RecordError("章后记录格式不对（chapters 不是对象）；没有覆盖原文件")
    for key, bucket in chapters.items():
        if not isinstance(bucket, dict):
            raise RecordError("章后记录第 %s 章不是对象；没有覆盖原文件" % key)
        for list_key in ("events", "reports", "state_changes"):
            if list_key not in bucket:
                bucket[list_key] = []
            if not isinstance(bucket[list_key], list):
                raise RecordError("章后记录第 %s 章的 %s 不是列表；没有覆盖原文件"
                                  % (key, list_key))
    data.setdefault("schema", 1)
    return data


def _save(root: str | Path, state: Dict[str, Any]) -> None:
    p = records_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    write_text(p, json.dumps(state, ensure_ascii=False, indent=2))


def _parse_chapter(value: Any) -> int:
    if isinstance(value, bool):
        raise RecordError("章号必须是从 1 开始的整数")
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise RecordError("章号必须是从 1 开始的整数")
    if n <= 0:
        raise RecordError("章号必须是从 1 开始的整数")
    return n


def _text(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise RecordError("%s不能为空" % label)
    return value.strip()


def _norm_state_kind(value: Any) -> str:
    s = str(value or "").strip()
    k = _STATE_KIND_ALIASES.get(s) or _STATE_KIND_ALIASES.get(s.lower())
    if not k:
        raise RecordError("状态变化只能是 mental / ownership / relationship"
                          "（人物心理状态 / 物品归属 / 人物关系状态）")
    return k


def _next_id(state: Dict[str, Any], prefix: str) -> str:
    best = 0
    for bucket in (state.get("chapters") or {}).values():
        if not isinstance(bucket, dict):
            continue
        for lk in ("events", "reports", "state_changes"):
            for rec in bucket.get(lk) or []:
                if not isinstance(rec, dict):
                    continue
                m = _ID_RE.match(str(rec.get("id") or ""))
                if m and m.group(1) == prefix:
                    best = max(best, int(m.group(2)))
    return "%s-%04d" % (prefix, best + 1)


def _chapter_bucket(state: Dict[str, Any], chapter: int, create: bool = False) -> Optional[Dict[str, Any]]:
    key = str(chapter)
    bucket = state.get("chapters", {}).get(key)
    if bucket is None:
        if not create:
            return None
        bucket = {"events": [], "reports": [], "state_changes": []}
        state.setdefault("chapters", {})[key] = bucket
    for lk in ("events", "reports", "state_changes"):
        bucket.setdefault(lk, [])
    return bucket


def _anchor(root: str | Path, chapter: int, quote: Any, start: Any = None,
            layer: str = "") -> Dict[str, Any]:
    if not isinstance(quote, str) or not quote.strip():
        raise RecordError("原文引文不能为空 —— 每条记录都必须能回本章正文逐字找到")
    try:
        return ea.make_anchor(root, chapter, quote, start=start, layer=layer or "")
    except ea.EvidenceError as e:
        raise RecordError(str(e))


def _entity_map(root: str | Path) -> Dict[str, Dict[str, Any]]:
    return er.valid_ids(root)


def _related(root: str | Path, ids: Any) -> Tuple[List[str], Dict[str, Dict[str, Any]]]:
    reg = _entity_map(root)
    if ids is None:
        return [], reg
    if not isinstance(ids, list):
        raise RecordError("相关实体必须是编号列表（不是单个名字或文本）")
    out: List[str] = []
    seen = set()
    for raw in ids:
        if not isinstance(raw, str) or not raw.strip():
            raise RecordError("相关实体只能填已有实体编号；空值或非字符串不接受")
        eid = raw.strip()
        if eid not in reg:
            raise RecordError("不是已有实体编号：%s（不能填名字或别类编号）" % eid)
        if eid not in seen:
            seen.add(eid)
            out.append(eid)
    return out, reg


def _review_record(rec: Dict[str, Any], root: str | Path) -> Dict[str, Any]:
    out = dict(rec)
    voided = rec.get("voided")
    if isinstance(voided, dict):
        review = {"ok": True, "status": "voided", "quote_ok": True,
                  "needs_review": False, "reason": "已作废（原因见 voided）"}
        needs = False
    else:
        review = ea.verify_anchor(rec.get("evidence"), root)
        needs = bool(review.get("needs_review") or review.get("status") == "invalid")
    out["evidence_review"] = review
    out["needs_review"] = needs
    out["is_voided"] = isinstance(voided, dict)
    if rec.get("kind") in STATE_KIND_LABELS:
        out["kind_label"] = STATE_KIND_LABELS[rec["kind"]]
    return out


def _chapter_view(state: Dict[str, Any], chapter: int, root: str | Path) -> Dict[str, Any]:
    bucket = _chapter_bucket(state, chapter, create=False) or {
        "events": [], "reports": [], "state_changes": []}
    events = [_review_record(r, root) for r in bucket.get("events") or [] if isinstance(r, dict)]
    reports = [_review_record(r, root) for r in bucket.get("reports") or [] if isinstance(r, dict)]
    changes = [_review_record(r, root) for r in bucket.get("state_changes") or []
               if isinstance(r, dict)]
    all_recs = events + reports + changes
    summary = {
        "events": len(events),
        "reports": len(reports),
        "state_changes": len(changes),
        "needs_review": sum(1 for r in all_recs if r.get("needs_review")),
        "voided": sum(1 for r in all_recs if r.get("is_voided")),
        "last_report_version": max([int(r.get("report_version") or 0) for r in reports] or [0]),
    }
    return {
        "chapter": chapter,
        "events": events,
        "reports": reports,
        "state_changes": changes,
        "summary": summary,
    }


def list_chapters(root: str | Path = ".") -> Dict[str, Any]:
    """返回有记录的章及其汇总（不把全文一次拉给界面）。"""
    state = _load(root)
    rows = []
    for n in sorted(int(k) for k in (state.get("chapters") or {}) if str(k).isdigit()):
        view = _chapter_view(state, n, root)
        rows.append({"chapter": n, "summary": view["summary"]})
    return {"chapters": rows, "summary": _total_summary(rows)}


def _total_summary(rows: List[Dict[str, Any]]) -> Dict[str, int]:
    total = {"events": 0, "reports": 0, "state_changes": 0,
             "needs_review": 0, "voided": 0}
    for row in rows:
        s = row.get("summary") or {}
        for k in total:
            total[k] += int(s.get(k) or 0)
    return total


def get_chapter_records(root: str | Path = ".", chapter: Any = None) -> Dict[str, Any]:
    n = _parse_chapter(chapter)
    state = _load(root)
    return _chapter_view(state, n, root)


def get_record(root: str | Path = ".", record_id: Any = None) -> Optional[Dict[str, Any]]:
    state = _load(root)
    rid = str(record_id or "").strip()
    for key, bucket in (state.get("chapters") or {}).items():
        for lk in ("events", "reports", "state_changes"):
            for rec in bucket.get(lk) or []:
                if isinstance(rec, dict) and rec.get("id") == rid:
                    return _review_record(rec, root)
    return None


def save_event(root: str | Path = ".", *, chapter: Any, title: Any, content: Any,
               quote: Any, related_entities: Any = None, start: Any = None,
               layer: str = "", confirmed: bool = False) -> Tuple[bool, Any]:
    """保存一条事件（作者确认）。成功返回 (True, 视图记录)。"""
    if confirmed is not True:
        return False, "保存章后记录必须由作者确认（缺少确认标记）"
    try:
        n = _parse_chapter(chapter)
        t = _text(title, "事件标题")
        c = _text(content, "事件内容")
        ids, _reg = _related(root, related_entities)
        anchor = _anchor(root, n, quote, start, layer)
        state = _load(root)
        bucket = _chapter_bucket(state, n, create=True)
        rid = _next_id(state, "ev")
        rec = {
            "id": rid,
            "chapter": n,
            "title": t,
            "content": c,
            "evidence": anchor,
            "related_entities": ids,
            "voided": None,
            "created_at": _now(),
        }
        bucket["events"].append(rec)
        _save(root, state)
        return True, _review_record(rec, root)
    except (RecordError, ea.EvidenceError) as e:
        return False, str(e)


def save_report(root: str | Path = ".", *, chapter: Any, summary: Any, quote: Any,
                issues: Any = None, related_entities: Any = None, start: Any = None,
                layer: str = "", confirmed: bool = False) -> Tuple[bool, Any]:
    """保存一版章报告；版本号和上一版编号由服务端生成。"""
    if confirmed is not True:
        return False, "保存章后记录必须由作者确认（缺少确认标记）"
    try:
        n = _parse_chapter(chapter)
        s = _text(summary, "报告小结")
        if issues is None:
            issue_list = []
        elif not isinstance(issues, list):
            raise RecordError("遗留问题必须是列表（最多 %d 条）" % MAX_ISSUES)
        else:
            if len(issues) > MAX_ISSUES:
                raise RecordError("遗留问题最多 %d 条（现在 %d 条）" % (MAX_ISSUES, len(issues)))
            issue_list = []
            for i, item in enumerate(issues, 1):
                if not isinstance(item, str) or not item.strip():
                    raise RecordError("第 %d 条遗留问题为空或不是文字" % i)
                issue_list.append(item.strip())
        ids, _reg = _related(root, related_entities)
        anchor = _anchor(root, n, quote, start, layer)
        state = _load(root)
        bucket = _chapter_bucket(state, n, create=True)
        reports = bucket.get("reports") or []
        prev = reports[-1] if reports else None
        prev_id = prev.get("id") if isinstance(prev, dict) else None
        version = max([int(r.get("report_version") or 0) for r in reports if isinstance(r, dict)] or [0]) + 1
        rid = _next_id(state, "rp")
        rec = {
            "id": rid,
            "chapter": n,
            "summary": s,
            "issues": issue_list,
            "evidence": anchor,
            "related_entities": ids,
            "report_version": version,
            "previous_report_id": prev_id,
            "voided": None,
            "created_at": _now(),
        }
        reports.append(rec)
        bucket["reports"] = reports
        _save(root, state)
        return True, _review_record(rec, root)
    except (RecordError, ea.EvidenceError) as e:
        return False, str(e)


def _kind_required(reg: Dict[str, Dict[str, Any]], eid: Any, label: str,
                   allowed: Tuple[str, ...]) -> Tuple[str, Dict[str, Any]]:
    if not isinstance(eid, str) or not eid.strip():
        raise RecordError("%s必须填已有实体编号" % label)
    key = eid.strip()
    entry = reg.get(key)
    if not entry:
        raise RecordError("%s不是已有实体编号：%s（不能填名字或别类编号）" % (label, key))
    if allowed and entry.get("kind") not in allowed:
        raise RecordError("%s 的类别不对：%s 是%s，只能是%s"
                          % (label, key, entry.get("kind_label") or entry.get("kind"),
                             " / ".join(allowed)))
    return key, entry


def save_state_change(root: str | Path = ".", *, chapter: Any, kind: Any,
                      subject_id: Any, quote: Any, object_id: Any = None,
                      from_value: Any = None, to_value: Any = None,
                      start: Any = None, layer: str = "",
                      confirmed: bool = False) -> Tuple[bool, Any]:
    """保存一条状态变化（人物心理 / 物品归属 / 人物关系）。"""
    if confirmed is not True:
        return False, "保存章后记录必须由作者确认（缺少确认标记）"
    try:
        n = _parse_chapter(chapter)
        k = _norm_state_kind(kind)
        reg = _entity_map(root)
        obj = None
        if k == "mental":
            subj, _e = _kind_required(reg, subject_id, "人物编号", ("character",))
            if object_id not in (None, ""):
                raise RecordError("人物心理状态只关联一个人物，不接受第二个实体编号")
            from_text = _text(from_value, "从什么心理状态")
            to_text = _text(to_value, "变成什么心理状态")
            if from_text == to_text:
                raise RecordError("状态变化的“从”和“到”不能相同")
        elif k == "relationship":
            subj, _e = _kind_required(reg, subject_id, "人物编号", ("character",))
            obj, _e2 = _kind_required(reg, object_id, "另一个人物编号", ("character",))
            if subj == obj:
                raise RecordError("人物关系状态必须关联两个不同人物")
            from_text = _text(from_value, "从什么关系状态")
            to_text = _text(to_value, "变成什么关系状态")
            if from_text == to_text:
                raise RecordError("状态变化的“从”和“到”不能相同")
        else:
            subj, _e = _kind_required(reg, subject_id, "物品编号", ("item",))
            if object_id not in (None, ""):
                raise RecordError("物品归属只填物品编号和前后归属，不接受第二个实体字段")
            from_text = "" if from_value is None else str(from_value).strip()
            to_text = "" if to_value is None else str(to_value).strip()
            if not from_text and not to_text:
                raise RecordError("物品归属至少填原归属或新归属（空串表示无主）")
            if from_text == to_text:
                raise RecordError("物品的原归属和新归属不能相同")
            for label, owner in (("原归属", from_text), ("新归属", to_text)):
                if owner:
                    _kind_required(reg, owner, label, ("character", "faction"))
        anchor = _anchor(root, n, quote, start, layer)
        state = _load(root)
        bucket = _chapter_bucket(state, n, create=True)
        rid = _next_id(state, "sc")
        rec = {
            "id": rid,
            "chapter": n,
            "kind": k,
            "subject_id": subj,
            "object_id": obj,
            "from": from_text,
            "to": to_text,
            "evidence": anchor,
            "voided": None,
            "created_at": _now(),
        }
        bucket["state_changes"].append(rec)
        _save(root, state)
        return True, _review_record(rec, root)
    except (RecordError, ea.EvidenceError) as e:
        return False, str(e)


def void_record(root: str | Path = ".", record_id: Any = None, reason: Any = "",
                confirmed: bool = False) -> Tuple[bool, Any]:
    """作废一条记录（必须写原因；不改原记录）。"""
    if confirmed is not True:
        return False, "作废章后记录必须由作者确认（缺少确认标记）"
    why = str(reason or "").strip()
    if not why:
        return False, "作废必须填写原因"
    rid = str(record_id or "").strip()
    if not rid:
        return False, "缺少记录编号"
    state = _load(root)
    for bucket in (state.get("chapters") or {}).values():
        if not isinstance(bucket, dict):
            continue
        for lk in ("events", "reports", "state_changes"):
            for rec in bucket.get(lk) or []:
                if isinstance(rec, dict) and rec.get("id") == rid:
                    if isinstance(rec.get("voided"), dict):
                        return False, "这条记录已经作废过了，不重复改记录"
                    rec["voided"] = {"reason": why, "at": _now()}
                    _save(root, state)
                    return True, _review_record(rec, root)
    return False, "没有这条章后记录：%s" % rid
