# -*- coding: utf-8 -*-
"""`/canon/ledger` 与 `/canon/card`：写前裁定卡 + 事实台账的读写（2026-12-30 · P0-1 第二刀）。

端点（本文件为唯一事实来源；实现在 `utils/fact_ledger.py`）：

| 方法 | 路径 | 干什么 | Agent 可调用 |
|---|---|---|---|
| GET  | `/canon/ledger?chapter=N` | 读事实台账 + 第 N 章裁定卡 + 写前体检结果 | ✅ 只读 |
| GET  | `/canon/provenance?chapter=N` | 读第 N 章逐句来源标签（P0-3 第二刀） | ✅ 只读 |
| GET  | `/canon/anchor/actions?chapter=N` | 列锚点动作回执（P0-3 第三刀） | ✅ 只读 |
| GET  | `/canon/lock/authorizations?chapter=N` | 列锁定句授权账（P0-3 第四刀） | ✅ 只读 |
| GET  | `/canon/anchors` | 读回归锚清单（P0-3 第六刀界面录入） | ✅ 只读 |
| POST | `/canon/card`   | **保存第 N 章裁定卡**（time_anchor 必填；旧版备份） | ❌ 403（GUI 双因子） |
| POST | `/canon/ledger` | **保存事实台账**（facts / cognition；旧版备份） | ❌ 403（GUI 双因子） |
| POST | `/canon/anchor/apply` | **按锚点原子替换一处引文**（quote+para_hash+reason） | ❌ 403（GUI 双因子） |
| POST | `/canon/anchor/revert` | **回退锚点动作**（单条 / 批次 / 轮次） | ❌ 403（GUI 双因子） |
| POST | `/canon/lock/authorize` | **登记锁定句授权**（证据 + 裁判源 + 作者点头） | ❌ 403（GUI 双因子） |
| POST | `/canon/anchors` | **保存回归锚清单**（整书/章 must_exist/must_not_exist） | ❌ 403（GUI 双因子） |

## 边界

- 校验判据只有一份：`fact_ledger.save_ledger/save_card` + `fact_ledger.check`；
  本文件只做参数/来源闸与响应形状，不复制冲突/物理量判定。
- 写入是作者动作（时间锚、事实口径归作者），进 `agent_guard.FORBIDDEN_IN_AGENT_MODE`
  且端点内 `agent_guard.gui_refusal` 双因子；只读 GET 不拦。
- 路径一律经 `api.ROOT`（`--root` 场景下不许读错书）；不调模型、不写正文。
"""
from __future__ import annotations

import nf_api as api


def _bad(msg, code=400):
    return code, {"ok": False, "error": str(msg)}


def _qs(h, key, default=""):
    try:
        q = h._query()
    except Exception:                                          # noqa: BLE001
        return default
    v = (q.get(key) or [default])[0]
    return str(v if v is not None else default).strip()


def _chapter_of(h, body=None):
    """章节号：优先 body.chapter，其次 ?chapter=，默认 1；非法值回落 1。"""
    raw = None
    if isinstance(body, dict):
        raw = body.get("chapter")
    if raw in (None, ""):
        raw = _qs(h, "chapter")
    try:
        n = int(raw)
    except (TypeError, ValueError):
        n = 1
    return n if n >= 1 else 1


def _gui_only(h, what):
    from utils import agent_guard
    code, why = agent_guard.gui_refusal(h.headers)
    if code is not None:
        return 403, {"ok": False, "code": code, "error": "%s被拒：%s" % (what, why)}
    return None


def _chapters(root):
    try:
        from utils.project_config import get_project_config
        cfg = get_project_config() or {}
        book = cfg.get("book") if isinstance(cfg.get("book"), dict) else {}
        return int(book.get("chapters") or 0)
    except Exception:                                          # noqa: BLE001
        return 0


def _snapshot(root, chapter):
    from utils import fact_ledger as fl
    ledger = fl.load_ledger(root)
    raw_card = fl.load_card(root, chapter, inherit=False)
    effective = fl.load_card(root, chapter, inherit=True)
    check = fl.check(root, chapter)
    return {
        "ok": True,
        "active": bool(fl.active(root)),
        "chapter": chapter,
        "chapters": _chapters(root),
        "ledger": ledger,
        "card": {
            "exists": bool(raw_card.get("exists")),
            "ok": bool(raw_card.get("ok")),
            "error": raw_card.get("error") or "",
            "data": raw_card.get("card"),
            "inherited": effective.get("inherited") or [],
            "warnings": effective.get("warnings") or [],
            "effective": effective.get("card") if effective.get("ok") else None,
        },
        "check": check,
    }


def handle_canon_ledger(h):
    """`GET /canon/ledger?chapter=N` —— 台账 + 裁定卡 + 写前体检（只读）。"""
    try:
        chapter = _chapter_of(h)
        return 200, _snapshot(str(api.ROOT), chapter)
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": "%s: %s" % (type(e).__name__, str(e)[:200])}


def handle_canon_provenance(h):
    """`GET /canon/provenance?chapter=N` —— 逐句来源标签（只读，不写盘）。"""
    try:
        chapter = _chapter_of(h)
        from utils import provenance as pv
        data = pv.summarize(str(api.ROOT), chapter)
        return 200, data
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": "%s: %s" % (type(e).__name__, str(e)[:200])}


def handle_canon_anchor_actions(h):
    """`GET /canon/anchor/actions?chapter=N` —— 列锚点动作回执（只读）。"""
    try:
        from utils import anchor_actions as aa
        q = h._query()
        chapter = None
        raw = (q.get("chapter") or [""])[0]
        if raw not in (None, ""):
            try:
                chapter = int(raw)
            except (TypeError, ValueError):
                return 400, {"ok": False, "error": "chapter 必须是正整数"}
        return 200, {"ok": True, "actions": aa.list_actions(str(api.ROOT), chapter)}
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": "%s: %s" % (type(e).__name__, str(e)[:200])}


def handle_canon_anchor_apply(h, body):
    """`POST /canon/anchor/apply` —— 按锚点原子替换（GUI 双因子 + 禁名单）。"""
    denied = _gui_only(h, "按锚点改正文")
    if denied:
        return denied
    from utils import anchor_actions as aa
    body = body if isinstance(body, dict) else {}
    ok, data = aa.apply(
        str(api.ROOT), body.get("chapter"), body.get("quote"),
        body.get("para_hash"), body.get("new_text"), body.get("reason"),
        layer=str(body.get("layer") or ""),
        round_id=str(body.get("round_id") or ""),
        auth_id=str(body.get("auth_id") or ""))
    if not ok:
        return 400, {"ok": False,
                     "error": data.get("detail") or data.get("error") or "锚点动作被拒绝",
                     "receipt": data}
    return 200, {"ok": True, "receipt": data}


def handle_canon_anchor_revert(h, body):
    """`POST /canon/anchor/revert` —— 单条 / 批次 / 轮次回退（GUI 双因子 + 禁名单）。"""
    denied = _gui_only(h, "回退锚点动作")
    if denied:
        return denied
    from utils import anchor_actions as aa
    body = body if isinstance(body, dict) else {}
    by = str(body.get("by") or "")
    if body.get("action_id"):
        ok, data = aa.revert(str(api.ROOT), str(body.get("action_id")), by=by)
    elif isinstance(body.get("action_ids"), list):
        ok, data = aa.revert_batch(str(api.ROOT), body.get("action_ids"), by=by)
    elif body.get("round_id"):
        ok, data = aa.revert_round(str(api.ROOT), str(body.get("round_id")), by=by)
    else:
        return 400, {"ok": False,
                     "error": "action_id / action_ids / round_id 至少给一个"}
    return (200 if ok else 400), data


def handle_canon_lock_authorize(h, body):
    """`POST /canon/lock/authorize` —— 作者登记一条锁定句授权（GUI 双因子 + 禁名单）。"""
    denied = _gui_only(h, "登记锁定句授权")
    if denied:
        return denied
    from utils import lock_auth as la
    body = body if isinstance(body, dict) else {}
    ok, data = la.authorize(
        str(api.ROOT), body.get("chapter"), body.get("locked_quote"),
        body.get("evidence"), body.get("arbiter"), body.get("authorized_by"),
        reason=body.get("reason") or "", replacement=body.get("replacement") or "")
    if not ok:
        return 400, {"ok": False, "error": data}
    return 200, {"ok": True, "authorization": data}


def handle_canon_lock_authorizations(h):
    """`GET /canon/lock/authorizations?chapter=N` —— 列授权账（只读）。"""
    try:
        from utils import lock_auth as la
        q = h._query()
        chapter = None
        raw = (q.get("chapter") or [""])[0]
        if raw not in (None, ""):
            try:
                chapter = int(raw)
            except (TypeError, ValueError):
                return 400, {"ok": False, "error": "chapter 必须是正整数"}
        ok, items, err = la.list_authorizations(str(api.ROOT), chapter)
        return (200 if ok else 500), {"ok": ok, "authorizations": items,
                                     "error": err}
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": "%s: %s" % (type(e).__name__, str(e)[:200])}


def handle_canon_anchors(h):
    """`GET /canon/anchors` —— 读回归锚清单（只读）。"""
    try:
        from utils import anchor_guard as ag
        data = ag.load_anchors(str(api.ROOT))
        data["active"] = bool(ag.active(str(api.ROOT)))
        data["check"] = ag.check_book(str(api.ROOT))
        return 200, data
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "anchors": [], "error": "%s: %s"
                     % (type(e).__name__, str(e)[:200])}


def handle_canon_anchors_save(h, body):
    """`POST /canon/anchors {anchors:[...]}` —— 保存回归锚（作者动作，GUI 双因子 + 禁名单）。"""
    denied = _gui_only(h, "保存回归锚")
    if denied:
        return denied
    from utils import anchor_guard as ag
    body = body if isinstance(body, dict) else {}
    raw = body.get("anchors")
    if raw is None:
        return _bad("anchors 必须是列表（要清空请传 []）")
    ok, msg, items = ag.save_anchors(str(api.ROOT), raw)
    if not ok:
        return _bad(msg)
    data = ag.load_anchors(str(api.ROOT))
    data["active"] = bool(ag.active(str(api.ROOT)))
    data["check"] = ag.check_book(str(api.ROOT))
    data["message"] = msg
    data["saved"] = len(items)
    return 200, data


def handle_canon_ledger_save(h, body):
    """`POST /canon/ledger {facts:[], cognition:[]}` —— 保存事实台账（作者动作）。"""
    from utils import fact_ledger as fl
    denied = _gui_only(h, "保存事实台账")
    if denied:
        return denied
    body = body if isinstance(body, dict) else {}
    if not isinstance(body.get("facts"), list):
        return _bad("facts 必须是列表（要清空请传 []）")
    if not isinstance(body.get("cognition"), list):
        return _bad("cognition 必须是列表（要清空请传 []）")
    ok, msg, _saved = fl.save_ledger(str(api.ROOT), body.get("facts"),
                                     body.get("cognition"))
    if not ok:
        return _bad(msg)
    chapter = _chapter_of(h, body)
    snap = _snapshot(str(api.ROOT), chapter)
    snap["message"] = msg
    return 200, snap


def handle_canon_card_save(h, body):
    """`POST /canon/card {...chapter, time_anchor, …}` —— 保存本章裁定卡（作者动作）。"""
    from utils import fact_ledger as fl
    denied = _gui_only(h, "保存本章裁定卡")
    if denied:
        return denied
    body = body if isinstance(body, dict) else {}
    chapter = _chapter_of(h, body)
    if chapter < 1:
        return _bad("chapter 必须是正整数")
    ok, msg, _saved = fl.save_card(str(api.ROOT), chapter, body)
    if not ok:
        return _bad(msg)
    snap = _snapshot(str(api.ROOT), chapter)
    snap["message"] = msg
    return 200, snap
