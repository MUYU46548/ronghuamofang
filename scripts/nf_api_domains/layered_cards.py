# -*- coding: utf-8 -*-
"""分层状态卡域（2026-12-23，第十二批接线：12-13 报告卡 5）。

只读：
  GET  /layered_cards → 规划卡（卷/篇/场景）+ 分卷状态卡 + 章段映射（`utils.layered_cards`）

作者动作（全部经 `_gui_only` 双因子；不调模型）：
  POST /layered_cards/planning      → 新增/更新卷/篇/场景规划卡
  POST /layered_cards/entity_state  → 新增/更新角色/势力在某卷的状态卡
  POST /layered_cards/chapter_scope → 设置某章对应的当前段（卷/篇/场景 + 参与实体）

字段上限、层级（篇→卷、场景→卷+篇）、实体编号校验都在数据层；这里只做转发。
数据存在 `data/state/layered_cards.json`（独立文件）；写函数要求 `confirmed=True`，
由本模块在 GUI 双因子通过后传入。GET 只读，不在 Agent 禁单里。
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


def _body(body):
    return body if isinstance(body, dict) else {}


def handle_layered_cards(h):
    """`GET /layered_cards`（只读、零 token）。"""
    try:
        from utils import layered_cards as lc
        data = lc.load_cards(_root())
        return 200, {"ok": True, **data}
    except Exception as e:                                   # noqa: BLE001
        from utils import layered_cards as lc
        if isinstance(e, lc.LayeredCardError):
            return _bad(e)
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_layered_cards_planning(h, body):
    """`POST /layered_cards/planning`（作者确认后保存规划卡）。"""
    guard = _gui(h, "保存分层规划卡")
    if guard:
        return guard
    try:
        from utils import layered_cards as lc
        b = _body(body)
        ok, res = lc.save_planning_card(
            _root(), b.get("level"), b.get("card_id"),
            volume=b.get("volume"), part=b.get("part"),
            premise=b.get("premise"), major_conflict=b.get("major_conflict"),
            key_turning_points=b.get("key_turning_points"),
            start_state=b.get("start_state"), end_state=b.get("end_state"),
            continuity_notes=b.get("continuity_notes"), confirmed=True)
        if not ok:
            return _bad(res)
        return 200, {"ok": True, "card": res,
                     "message": "已保存 %s 规划卡 %s"
                                % (b.get("level"), b.get("card_id"))}
    except Exception as e:                                   # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_layered_cards_entity_state(h, body):
    """`POST /layered_cards/entity_state`（角色/势力在某卷的状态卡）。"""
    guard = _gui(h, "保存分卷状态卡")
    if guard:
        return guard
    try:
        from utils import layered_cards as lc
        b = _body(body)
        ok, res = lc.save_entity_state_card(
            _root(), b.get("volume"), b.get("entity_id"),
            participation_scope=b.get("participation_scope"),
            current_goal=b.get("current_goal"), start_state=b.get("start_state"),
            planned_end_state=b.get("planned_end_state"),
            arc_progress=b.get("arc_progress"),
            psychological_state=b.get("psychological_state"),
            public_state=b.get("public_state"),
            hidden_state=b.get("hidden_state"), confirmed=True)
        if not ok:
            return _bad(res)
        return 200, {"ok": True, "card": res,
                     "message": "已保存卷 %s / %s 的分卷状态卡"
                                % (res.get("volume"), res.get("entity_id"))}
    except Exception as e:                                   # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_layered_cards_chapter_scope(h, body):
    """`POST /layered_cards/chapter_scope`（某章的当前段）。"""
    guard = _gui(h, "设置章段映射")
    if guard:
        return guard
    try:
        from utils import layered_cards as lc
        b = _body(body)
        ok, res = lc.set_chapter_scope(
            _root(), b.get("chapter"), volume=b.get("volume"), part=b.get("part"),
            scene=b.get("scene"), participants=b.get("participants"), confirmed=True)
        if not ok:
            return _bad(res)
        return 200, {"ok": True, "scope": res,
                     "message": "已设置第 %s 章的当前段" % b.get("chapter")}
    except Exception as e:                                   # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


ROUTES = (
    ("GET", "/layered_cards", handle_layered_cards),
    ("POST", "/layered_cards/planning", handle_layered_cards_planning),
    ("POST", "/layered_cards/entity_state", handle_layered_cards_entity_state),
    ("POST", "/layered_cards/chapter_scope", handle_layered_cards_chapter_scope),
)
