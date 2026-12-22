# -*- coding: utf-8 -*-
"""世界规则卡域（2026-12-22，12-13 报告卡 7）。

只读：
  GET /world_rule_cards[?status=]  → 规则卡列表 + 状态汇总
作者动作（GUI 双因子；写入口；不调模型）：
  POST /world_rule_cards/draft     → 从现有规则条目生成草稿（待作者确认）
  POST /world_rule_cards/confirm   → 确认一条草稿（{id}）
  POST /world_rule_cards/discard   → 放弃一条草稿（{id}）

确认前草稿不进写作上下文（`utils.writing_context` 只取 confirmed）。
"""
from __future__ import annotations

from pathlib import Path


def _root():
    import nf_api as api
    return Path(api.ROOT)


def _bad(msg):
    return 400, {"ok": False, "error": str(msg)}


def _gui(h, what):
    from nf_api_domains.project import _gui_only
    return _gui_only(h, what)


def handle_world_rule_cards(h):
    """`GET /world_rule_cards[?status=]`（只读）。"""
    try:
        from utils import world_rule_cards as wrc
        q = h._query() if hasattr(h, "_query") else {}
        status = (q.get("status") or [""])[0] or None
        data = wrc.list_cards(_root(), status=status)
        return 200, {"ok": True, **data}
    except Exception as e:                                   # noqa: BLE001
        from utils import world_rule_cards as wrc
        if isinstance(e, wrc.RuleCardError):
            return _bad(e)
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_world_rule_cards_draft(h, body):
    """`POST /world_rule_cards/draft`（从现有规则生成草稿；作者动作）。"""
    guard = _gui(h, "生成世界规则草稿")
    if guard:
        return guard
    try:
        from utils import world_rule_cards as wrc
        ok, res = wrc.draft_from_sources(_root(), confirmed=True)
        if not ok:
            return _bad(res)
        return 200, {"ok": True, **res,
                     "message": "已生成 %d 条世界规则草稿（待作者确认；确认前不进写作上下文）"
                                % res.get("created", 0)}
    except Exception as e:                                   # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_world_rule_cards_confirm(h, body):
    """`POST /world_rule_cards/confirm {id}`（作者确认）。"""
    guard = _gui(h, "确认世界规则卡")
    if guard:
        return guard
    try:
        from utils import world_rule_cards as wrc
        b = body or {}
        ok, res = wrc.confirm_card(_root(), b.get("id"), confirmed=True)
        if not ok:
            return _bad(res)
        return 200, {"ok": True, "card": res,
                     "message": "已确认 %s（现在会进入写作上下文）" % res.get("id")}
    except Exception as e:                                   # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_world_rule_cards_discard(h, body):
    """`POST /world_rule_cards/discard {id}`（放弃草稿）。"""
    guard = _gui(h, "放弃世界规则草稿")
    if guard:
        return guard
    try:
        from utils import world_rule_cards as wrc
        b = body or {}
        ok, res = wrc.discard_card(_root(), b.get("id"), confirmed=True)
        if not ok:
            return _bad(res)
        return 200, {"ok": True, "card": res,
                     "message": "已放弃 %s（不会进入写作上下文）" % res.get("id")}
    except Exception as e:                                   # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


ROUTES = (
    ("GET", "/world_rule_cards", handle_world_rule_cards),
    ("POST", "/world_rule_cards/draft", handle_world_rule_cards_draft),
    ("POST", "/world_rule_cards/confirm", handle_world_rule_cards_confirm),
    ("POST", "/world_rule_cards/discard", handle_world_rule_cards_discard),
)
