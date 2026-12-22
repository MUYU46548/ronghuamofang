# -*- coding: utf-8 -*-
"""伏笔账本（2026-12-22，12-13 报告卡 2）。

## 做什么

在证据锚定底座（``utils.evidence_anchor``）之上，给每一条伏笔一条可确认的生命周期：
已计划 -> 已埋设 / 已放弃；已埋设 -> 已收回 / 已放弃 / 已计划；已收回 -> 已放弃 / 已埋设；
已放弃 -> 已计划 / 已埋设。其余切换一律拒绝。

埋设证据、收回证据都必须是 ``evidence_anchor.make_anchor()`` 产出的六项锚点
（chapter_id / version / revision_id / start / quote / content_hash），写入前会回当前章
正文逐字核对。锚点一旦写入就不再替换；正文后来变化只在读视图里标 needs_review，
作废必须写原因且不改动原锚点/引文。

## 数据（``data/state/foreshadow_ledger.json``）

    {
      "schema": 1,
      "written_scopes": ["volume:1", "part:vol1-part2"],
      "records": [
        {
          "id": "fl-0001",
          "title": "……",                       # <= 120 字
          "content": "……",                     # <= 12000 字
          "target_effect": "……",
          "planting_position": {"scope": "volume", "id": "1"},
          "resolution_position": {"scope": "scene", "id": "vol1-p2-s3"},
          "status": "planned",                 # planned/planted/resolved/abandoned
          "planted_evidence": null,            # 六项锚点或 null
          "resolved_evidence": null,
          "planted_evidence_void": null,       # {reason, at} 或 null
          "resolved_evidence_void": null,
          "version": 1,                        # 本条记录改过几版，从 1 起
          "created_at": "2026-12-22T19:50:00",
          "updated_at": "2026-12-22T19:50:00"
        }
      ]
    }

位置只有三种范围：``volume``（卷）、``part``（篇）、``scene``（场景）；``id`` 是该范围的
编号或名称（字符串）。``written_scopes`` 记作者/系统明确标为“已写完”的范围，键是
``<scope>:<id>``（也接受 ``卷:1`` 等中文写法，写入时归一化为英文）。

读视图在原始记录上额外给出四个派生字段（不落盘）：
``planted_needs_review`` / ``resolved_needs_review`` / ``overdue`` /
``resolution_scope_written``。前两个由锚点只读复核；``overdue`` 只对“状态=已埋设、
回收范围已标记为写完、却没有有效收回证据”的记录为真。作废过的证据不算有效证据。

## 边界

- 纯标准库、零模型调用；除写函数外不写盘。
- 没有删除记录、没有改标题/正文/位置的入口；证据锚点写入后不可替换（只能作废）。
- 状态切换不自动补证据：进入“已埋设”前必须先有未作废的埋设证据；进入“已收回”前
  必须先有未作废的埋设证据与收回证据。
- 行为参考公开的 AI_NovelGenerator 做法（AGPL-3.0），本实现独立编写，未复制其源码/
  提示词/素材，未将其列为依赖；见 THIRD-PARTY.md 与 docs 评估报告。
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from utils import evidence_anchor as ea
from utils.file_io import read_text, write_text

LEDGER_REL = "data/state/foreshadow_ledger.json"
STATUSES = ("planned", "planted", "resolved", "abandoned")
SCOPES = ("volume", "part", "scene")

TITLE_MAX = 120
CONTENT_MAX = 12000

ALLOWED_TRANSITIONS = {
    "planned": ("planted", "abandoned"),
    "planted": ("resolved", "abandoned", "planned"),
    "resolved": ("abandoned", "planted"),
    "abandoned": ("planned", "planted"),
}

_STATUS_LABEL = {
    "planned": "已计划",
    "planted": "已埋设",
    "resolved": "已收回",
    "abandoned": "已放弃",
}

_STATUS_ALIASES = {
    "planned": "planned", "计划": "planned", "已计划": "planned",
    "planted": "planted", "埋设": "planted", "已埋设": "planted",
    "resolved": "resolved", "收回": "resolved", "已收回": "resolved",
    "回收": "resolved", "已回收": "resolved",
    "abandoned": "abandoned", "放弃": "abandoned", "已放弃": "abandoned",
}

_KIND_ALIASES = {
    "planted": "planted", "埋设": "planted", "埋点": "planted",
    "resolved": "resolved", "收回": "resolved", "回收": "resolved",
}

_SCOPE_ALIASES = {
    "volume": "volume", "卷": "volume", "分卷": "volume",
    "part": "part", "篇": "part", "部": "part",
    "scene": "scene", "场景": "scene", "场": "scene",
}

_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")


class LedgerError(ValueError):
    """账本数据或输入不合法。"""


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


def ledger_path(root: str | Path = ".") -> Path:
    return Path(root) / LEDGER_REL


def _empty_state() -> Dict[str, Any]:
    return {"schema": 1, "written_scopes": [], "records": []}


def _load(root: str | Path) -> Dict[str, Any]:
    p = ledger_path(root)
    if not p.exists():
        return _empty_state()
    try:
        data = json.loads(read_text(p))
    except (OSError, ValueError, UnicodeError) as e:
        raise LedgerError("伏笔账本读不出来（%s）；没有覆盖原文件" % str(e)[:160])
    if not isinstance(data, dict) or not isinstance(data.get("records"), list):
        raise LedgerError("伏笔账本格式不对（缺 records 列表）；没有覆盖原文件")
    data.setdefault("schema", 1)
    if not isinstance(data.get("written_scopes"), list):
        data["written_scopes"] = []
    return data


def _save(root: str | Path, state: Dict[str, Any]) -> None:
    p = ledger_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    write_text(p, json.dumps(state, ensure_ascii=False, indent=2))


def _find(state: Dict[str, Any], record_id: Any) -> Optional[Dict[str, Any]]:
    rid = str(record_id or "")
    for rec in state.get("records") or []:
        if isinstance(rec, dict) and rec.get("id") == rid:
            return rec
    return None


def _norm_status(value: Any) -> str:
    s = str(value or "").strip()
    st = _STATUS_ALIASES.get(s) or _STATUS_ALIASES.get(s.lower())
    if not st:
        raise LedgerError("状态只能是 planned / planted / resolved / abandoned"
                          "（已计划 / 已埋设 / 已收回 / 已放弃）")
    return st


def _norm_kind(value: Any) -> str:
    s = str(value or "").strip().lower()
    if s.endswith("_evidence"):
        s = s[:-len("_evidence")]
    kind = _KIND_ALIASES.get(s)
    if not kind:
        raise LedgerError("证据种类只能是 planted（埋设）或 resolved（收回）")
    return kind


def _norm_scope(value: Any) -> str:
    s = str(value or "").strip().lower()
    sc = _SCOPE_ALIASES.get(s)
    if not sc:
        raise LedgerError("位置范围只能是 volume / part / scene（卷 / 篇 / 场景）")
    return sc


def _norm_scope_id(value: Any) -> str:
    if isinstance(value, bool) or value is None:
        raise LedgerError("位置编号不能为空")
    s = str(value).strip()
    if not s:
        raise LedgerError("位置编号不能为空")
    return s


def _norm_position(value: Any, label: str) -> Dict[str, str]:
    """把位置归一化为 {scope, id}；接受对象或 "volume:1" / "卷:1" 字符串。"""
    if isinstance(value, str):
        m = re.match(r"^\s*([^:：]+?)\s*[:：]\s*(.+?)\s*$", value)
        if not m:
            raise LedgerError("%s 要写成 {scope, id} 或 \"卷:1\" 这种形式" % label)
        return {"scope": _norm_scope(m.group(1)), "id": _norm_scope_id(m.group(2))}
    if not isinstance(value, dict):
        raise LedgerError("%s 必填：{scope: volume|part|scene, id: ...}" % label)
    raw_scope = value.get("scope", value.get("kind", value.get("type")))
    raw_id = value.get("id", value.get("ref"))
    return {"scope": _norm_scope(raw_scope), "id": _norm_scope_id(raw_id)}


def scope_key(position: Any) -> str:
    pos = _norm_position(position, "位置")
    return "%s:%s" % (pos["scope"], pos["id"])


def _check_text(value: Any, label: str, max_len: int, required: bool) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise LedgerError("%s 必须是字符串" % label)
    if required and not value.strip():
        raise LedgerError("%s 不能为空" % label)
    if len(value) > max_len:
        raise LedgerError("%s 太长了（最多 %d 字，现在 %d 字）" % (label, max_len, len(value)))
    return value


def _next_id(state: Dict[str, Any]) -> str:
    used = {str(r.get("id")) for r in state.get("records") or [] if isinstance(r, dict)}
    n = 1
    while ("fl-%04d" % n) in used:
        n += 1
    return "fl-%04d" % n


def _anchor_review(record: Dict[str, Any], kind: str, root: str | Path,
                   ) -> Tuple[Dict[str, Any], bool]:
    anchor = record.get(kind + "_evidence")
    void = record.get(kind + "_evidence_void")
    if not isinstance(anchor, dict):
        return {"ok": True, "status": "missing", "quote_ok": False,
                "needs_review": False, "reason": "还没有证据"}, False
    if isinstance(void, dict):
        return {"ok": True, "status": "voided", "quote_ok": True,
                "needs_review": False, "reason": "已作废（原因见 evidence_void）"}, False
    review = ea.verify_anchor(anchor, root)
    needs = bool(review.get("needs_review") or review.get("status") == "invalid")
    return review, needs


def _enrich(record: Dict[str, Any], root: str | Path,
            scope_set: set) -> Dict[str, Any]:
    out = dict(record)
    planted_review, planted_needs = _anchor_review(record, "planted", root)
    resolved_review, resolved_needs = _anchor_review(record, "resolved", root)
    out["planted_evidence_review"] = planted_review
    out["resolved_evidence_review"] = resolved_review
    out["planted_needs_review"] = planted_needs
    out["resolved_needs_review"] = resolved_needs
    res_pos = record.get("resolution_position")
    written = False
    try:
        written = bool(res_pos) and scope_key(res_pos) in scope_set
    except LedgerError:
        written = False
    out["resolution_scope_written"] = written
    resolved_valid = (isinstance(record.get("resolved_evidence"), dict)
                      and not isinstance(record.get("resolved_evidence_void"), dict))
    out["overdue"] = bool(record.get("status") == "planted"
                          and written and not resolved_valid)
    return out


def list_ledger(root: str | Path = ".", status: Optional[str] = None) -> Dict[str, Any]:
    """返回账本只读视图（记录带派生标记 + 超期清单 + 汇总）。"""
    state = _load(root)
    scope_set = {str(s) for s in (state.get("written_scopes") or [])}
    want = _norm_status(status) if status not in (None, "") else None
    records = []
    for rec in state.get("records") or []:
        if not isinstance(rec, dict):
            continue
        if want and rec.get("status") != want:
            continue
        records.append(_enrich(rec, root, scope_set))
    overdue = [r for r in records if r.get("overdue")]
    summary = {
        "total": len(records),
        "planned": sum(1 for r in records if r.get("status") == "planned"),
        "planted": sum(1 for r in records if r.get("status") == "planted"),
        "resolved": sum(1 for r in records if r.get("status") == "resolved"),
        "abandoned": sum(1 for r in records if r.get("status") == "abandoned"),
        "overdue": len(overdue),
        "needs_review": sum(1 for r in records
                            if r.get("planted_needs_review") or r.get("resolved_needs_review")),
    }
    return {
        "schema": state.get("schema", 1),
        "written_scopes": sorted(scope_set),
        "records": records,
        "overdue": overdue,
        "overdue_ids": [r.get("id") for r in overdue],
        "summary": summary,
    }


def get_record(root: str | Path = ".", record_id: Any = None) -> Optional[Dict[str, Any]]:
    state = _load(root)
    scope_set = {str(s) for s in (state.get("written_scopes") or [])}
    rec = _find(state, record_id)
    return _enrich(rec, root, scope_set) if rec else None


def create_record(root: str | Path = ".", *, title: Any, content: Any,
                  target_effect: Any = "", planting_position: Any = None,
                  resolution_position: Any = None, record_id: Any = None,
                  ) -> Tuple[bool, Any]:
    """新建一条伏笔（初始状态固定为已计划）。成功返回 (True, 记录)。"""
    try:
        t = _check_text(title, "标题", TITLE_MAX, True)
        c = _check_text(content, "内容", CONTENT_MAX, True)
        eff = _check_text(target_effect, "期望效果", CONTENT_MAX, False)
        pp = _norm_position(planting_position, "计划埋设位置")
        rp = _norm_position(resolution_position, "计划收回位置")
        state = _load(root)
        if record_id not in (None, ""):
            rid = str(record_id).strip()
            if not _ID_RE.match(rid):
                raise LedgerError("记录编号只能用字母/数字/下划线/短横线（1-64 字符）")
            if _find(state, rid):
                raise LedgerError("记录编号已存在：%s" % rid)
        else:
            rid = _next_id(state)
        now = _now()
        rec = {
            "id": rid,
            "title": t,
            "content": c,
            "target_effect": eff,
            "planting_position": pp,
            "resolution_position": rp,
            "status": "planned",
            "planted_evidence": None,
            "resolved_evidence": None,
            "planted_evidence_void": None,
            "resolved_evidence_void": None,
            "version": 1,
            "created_at": now,
            "updated_at": now,
        }
        state.setdefault("records", []).append(rec)
        _save(root, state)
        return True, _enrich(rec, root, {str(s) for s in state.get("written_scopes") or []})
    except LedgerError as e:
        return False, str(e)


def set_evidence(root: str | Path = ".", record_id: Any = None, kind: Any = None,
                 chapter: Any = None, quote: Any = None, *, start: Any = None,
                 layer: str = "") -> Tuple[bool, str]:
    """给一条伏笔写入埋设/收回证据（六项锚点），写前逐字回当前章正文核对。"""
    try:
        k = _norm_kind(kind)
    except LedgerError as e:
        return False, str(e)
    if not isinstance(quote, str) or quote == "":
        return False, "引文不能为空（空着就保持未核对，不冒充已锚定）"
    if len(quote) > ea.MAX_QUOTE_CHARS:
        return False, "引文太长了（上限 %d 字）" % ea.MAX_QUOTE_CHARS
    try:
        n = int(chapter)
    except (TypeError, ValueError):
        return False, "章号必须是从 1 开始的整数"
    if n <= 0:
        return False, "章号必须是从 1 开始的整数"
    state = _load(root)
    rec = _find(state, record_id)
    if not rec:
        return False, "没有这条伏笔：%s" % record_id
    field = k + "_evidence"
    if rec.get(field):
        return False, ("这条伏笔的%s证据已经锚定且不可修改；"
                       "要更换只能作废并说明原因（原引文与锚点原样保留）"
                       % ("埋设" if k == "planted" else "收回"))
    try:
        anchor = ea.make_anchor(root, n, quote, start=start, layer=layer)
    except ea.EvidenceError as e:
        return False, str(e)
    rec[field] = anchor
    rec["version"] = int(rec.get("version") or 1) + 1
    rec["updated_at"] = _now()
    _save(root, state)
    return True, ("已记下 %s 的%s证据并锚定到第 %d 章 v%d（偏移 %d）"
                  % (record_id, "埋设" if k == "planted" else "收回",
                     n, anchor.get("version", 0), anchor.get("start", 0)))


def void_evidence(root: str | Path = ".", record_id: Any = None, kind: Any = None,
                  reason: Any = "") -> Tuple[bool, str]:
    """作废一条已锚定的证据。必须写原因；不改动原引文/锚点。"""
    why = str(reason or "").strip()
    if not why:
        return False, "作废必须填写原因"
    try:
        k = _norm_kind(kind)
    except LedgerError as e:
        return False, str(e)
    state = _load(root)
    rec = _find(state, record_id)
    if not rec:
        return False, "没有这条伏笔：%s" % record_id
    field = k + "_evidence"
    if not isinstance(rec.get(field), dict):
        return False, "这条伏笔没有已锚定的%s证据可作废" % ("埋设" if k == "planted" else "收回")
    vk = field + "_void"
    if isinstance(rec.get(vk), dict):
        return False, "这条证据已经作废过了，不重复改记录"
    rec[vk] = {"reason": why, "at": _now()}
    rec["version"] = int(rec.get("version") or 1) + 1
    rec["updated_at"] = _now()
    _save(root, state)
    return True, "已作废 %s 的%s证据；原引文与锚点原样保留" % (
        record_id, "埋设" if k == "planted" else "收回")


def _evidence_ready(rec: Dict[str, Any], kind: str) -> bool:
    anchor = rec.get(kind + "_evidence")
    void = rec.get(kind + "_evidence_void")
    return isinstance(anchor, dict) and not isinstance(void, dict)


def set_status(root: str | Path = ".", record_id: Any = None,
               status: Any = None) -> Tuple[bool, str]:
    """按固定路线切换状态；证据不齐时拒绝进入已埋设/已收回。"""
    try:
        to = _norm_status(status)
    except LedgerError as e:
        return False, str(e)
    state = _load(root)
    rec = _find(state, record_id)
    if not rec:
        return False, "没有这条伏笔：%s" % record_id
    try:
        cur = _norm_status(rec.get("status"))
    except LedgerError:
        cur = "planned"
    if to == cur:
        return True, "状态没有变化：%s（%s）" % (record_id, _STATUS_LABEL[cur])
    allowed = ALLOWED_TRANSITIONS.get(cur, ())
    if to not in allowed:
        return False, ("不允许从%s直接变成%s。当前状态只能转：%s"
                       % (_STATUS_LABEL[cur], _STATUS_LABEL[to],
                          " / ".join(_STATUS_LABEL[x] for x in allowed) or "（无）"))
    if to == "planted" and not _evidence_ready(rec, "planted"):
        return False, "变成已埋设前，必须先有用“埋设证据”记下并锚定好的原文引文"
    if to == "resolved":
        if not _evidence_ready(rec, "planted"):
            return False, "变成已收回前，必须已有未作废的埋设证据"
        if not _evidence_ready(rec, "resolved"):
            return False, "变成已收回前，必须先有用“收回证据”记下并锚定好的原文引文"
    rec["status"] = to
    rec["version"] = int(rec.get("version") or 1) + 1
    rec["updated_at"] = _now()
    _save(root, state)
    return True, "已把 %s 从%s改为%s" % (record_id, _STATUS_LABEL[cur], _STATUS_LABEL[to])


def mark_scope_written(root: str | Path = ".", scope: Any = None, scope_id: Any = None,
                       written: bool = True) -> Tuple[bool, str]:
    """标记/取消标记一个范围（卷/篇/场景）已写完；超期清单只读这个标记。"""
    try:
        sc = _norm_scope(scope)
        sid = _norm_scope_id(scope_id)
    except LedgerError as e:
        return False, str(e)
    key = "%s:%s" % (sc, sid)
    state = _load(root)
    scopes = {str(x) for x in (state.get("written_scopes") or [])}
    if written:
        if key in scopes:
            return True, "范围已经是已写完：%s" % key
        scopes.add(key)
    else:
        if key not in scopes:
            return True, "范围本来就没有标记为已写完：%s" % key
        scopes.discard(key)
    state["written_scopes"] = sorted(scopes)
    _save(root, state)
    return True, ("已标记为写完：%s" if written else "已取消已写完标记：%s") % key
