# -*- coding: utf-8 -*-
"""章后记录域（2026-12-22，12-13 报告卡 3）。

只读：
  GET  /chapter_records            → 有记录的章汇总（?chapter=N 取该章明细）
  GET  /chapter_records/entities   → 当前实体编号注册表（角色/地点/势力/物品/规则/设定）

作者确认后的保存入口（全部经 `_gui_only` 双因子；Agent 模式下另在禁单里）：
  POST /chapter_records/events       → 事件
  POST /chapter_records/reports      → 章报告（版本号/上一版编号服务端生成）
  POST /chapter_records/state-changes → 状态变化（心理 / 物品归属 / 人物关系）
  POST /chapter_records/void         → 作废（必须写原因，不改原记录）

这里不调用模型；没有“模型输出直接写入记录”的通道。
"""
from __future__ import annotations

from pathlib import Path


def _root():
    import nf_api as api
    return Path(api.ROOT)


def _gui(h, what):
    from nf_api_domains.project import _gui_only
    return _gui_only(h, what)


def _bad(msg):
    return 400, {"ok": False, "error": str(msg)}


def handle_chapter_records(h):
    """`GET /chapter_records`（或 ?chapter=N）。只读、零 token。"""
    try:
        from utils import chapter_records as cr
        q = h._query() if hasattr(h, "_query") else {}
        raw = (q.get("chapter") or [""])[0]
        if str(raw).strip():
            data = cr.get_chapter_records(_root(), chapter=raw)
        else:
            data = cr.list_chapters(_root())
        return 200, {"ok": True, **data}
    except Exception as e:                                   # noqa: BLE001
        from utils import chapter_records as cr
        if isinstance(e, cr.RecordError):
            return _bad(e)
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_chapter_records_entities(h):
    """`GET /chapter_records/entities` → 实体编号注册表（只读）。"""
    try:
        from utils import entity_registry as er
        data = er.load_registry(_root())
        return 200, {"ok": True, **data}
    except Exception as e:                                   # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_chapter_records_event(h, body):
    """`POST /chapter_records/events`（作者确认后保存事件）。"""
    guard = _gui(h, "保存章后事件")
    if guard:
        return guard
    try:
        from utils import chapter_records as cr
        b = body if isinstance(body, dict) else {}
        ok, res = cr.save_event(
            _root(), chapter=b.get("chapter"), title=b.get("title"),
            content=b.get("content"), quote=b.get("quote"),
            related_entities=b.get("related_entities"), start=b.get("start"),
            layer=b.get("layer") or "", confirmed=True)
        if not ok:
            return _bad(res)
        return 200, {"ok": True, "record": res,
                     "message": "已保存事件 %s（第 %d 章）"
                                % (res.get("id"), int(res.get("chapter") or 0))}
    except Exception as e:                                   # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_chapter_records_report(h, body):
    """`POST /chapter_records/reports`（版本号由服务端递增）。"""
    guard = _gui(h, "保存章报告")
    if guard:
        return guard
    try:
        from utils import chapter_records as cr
        b = body if isinstance(body, dict) else {}
        if b.get("report_version") not in (None, "") or b.get("previous_report_id") not in (None, ""):
            return _bad("报告版本号和上一版编号由服务端按保存顺序生成，不能指定")
        ok, res = cr.save_report(
            _root(), chapter=b.get("chapter"), summary=b.get("summary"),
            quote=b.get("quote"), issues=b.get("issues"),
            related_entities=b.get("related_entities"), start=b.get("start"),
            layer=b.get("layer") or "", confirmed=True)
        if not ok:
            return _bad(res)
        return 200, {"ok": True, "record": res,
                     "message": "已保存第 %d 章报告 v%d（上一版：%s）"
                                % (int(res.get("chapter") or 0),
                                   int(res.get("report_version") or 0),
                                   res.get("previous_report_id") or "无")}
    except Exception as e:                                   # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_chapter_records_state_change(h, body):
    """`POST /chapter_records/state-changes`（人物心理 / 物品归属 / 人物关系）。"""
    guard = _gui(h, "保存章后状态变化")
    if guard:
        return guard
    try:
        from utils import chapter_records as cr
        b = body if isinstance(body, dict) else {}
        ok, res = cr.save_state_change(
            _root(), chapter=b.get("chapter"), kind=b.get("kind"),
            subject_id=b.get("subject_id"), object_id=b.get("object_id"),
            from_value=b.get("from", b.get("from_value")),
            to_value=b.get("to", b.get("to_value")),
            quote=b.get("quote"), start=b.get("start"),
            layer=b.get("layer") or "", confirmed=True)
        if not ok:
            return _bad(res)
        return 200, {"ok": True, "record": res,
                     "message": "已保存%s %s（第 %d 章）"
                                % (cr.STATE_KIND_LABELS.get(res.get("kind"), "状态变化"),
                                   res.get("id"), int(res.get("chapter") or 0))}
    except Exception as e:                                   # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_chapter_records_void(h, body):
    """`POST /chapter_records/void`（必须写原因，不改原记录）。"""
    guard = _gui(h, "作废章后记录")
    if guard:
        return guard
    try:
        from utils import chapter_records as cr
        b = body if isinstance(body, dict) else {}
        ok, res = cr.void_record(_root(), b.get("id"), b.get("reason") or "",
                                 confirmed=True)
        if not ok:
            return _bad(res)
        return 200, {"ok": True, "record": res,
                     "message": "已作废记录 %s；原内容保留" % b.get("id")}
    except Exception as e:                                   # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


ROUTES = (
    ("GET", "/chapter_records", handle_chapter_records),
    ("GET", "/chapter_records/entities", handle_chapter_records_entities),
    ("POST", "/chapter_records/events", handle_chapter_records_event),
    ("POST", "/chapter_records/reports", handle_chapter_records_report),
    ("POST", "/chapter_records/state-changes", handle_chapter_records_state_change),
    ("POST", "/chapter_records/void", handle_chapter_records_void),
)
