# -*- coding: utf-8 -*-
"""存量库整理：HTTP 入口（2026-12-05）。

对应命令行的两条（`vault-plan` / `vault-candidates` / `setting-export`），
给界面用。三条口径与命令行**同一份实现**，这里只做参数搬运 —— 不许在 HTTP 层
长出第二套判断（否则界面与命令行迟早说两套话）。

闸门：
- `GET /vault/plan`、`POST /vault/candidates`（dry_run 必真）—— 只读，Agent 也可调；
- `POST /vault/export` —— **要写盘**（沙盒或导出目录），要求 GUI 双因子 +
  在 agent 禁名单里，与“写设定集”同一档：生成物可以由谁算，但落到用户盘上要作者点头。
"""

from __future__ import annotations

from pathlib import Path

import nf_api as api


def _dir_of(h, body):
    """取目录参数：body 优先，其次 query。

    ⚠ 查询串必须走 `h._query()`（返回 dict[str, list[str]]）——
    2026-12-05 实测：`getattr(h, "query", None)` 拿不到，盘点的 dir 恒为空，
    界面会一直显示“缺 dir”。
    """
    raw = ""
    if isinstance(body, dict):
        raw = str(body.get("dir") or "")
    if not raw:
        try:
            q = h._query() or {}
            raw = (q.get("dir") or [""])[0]
        except Exception:                                      # noqa: BLE001
            raw = ""
    return str(raw).strip()


def handle_vault_plan(h, body=None):
    """`GET /vault/plan?dir=...` —— 只读盘点：资料 / 元文件 / 重复 / 同名冲突。"""
    d = _dir_of(h, body)
    if not d:
        return 400, {"ok": False, "error": "缺 dir：要盘点的目录（Obsidian 库或任意 Markdown 目录）"}
    if not Path(d).is_dir():
        return 400, {"ok": False, "error": "目录不存在：%s" % d}
    try:
        from utils.vault_inventory import plan
        return 200, {"ok": True, "plan": plan(d)}
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": "%s: %s" % (type(e).__name__, str(e)[:200])}


def handle_vault_candidates(h, body):
    """`POST /vault/candidates {dir, limit?}` —— **只列不写**：资料 → 候选词条。"""
    d = _dir_of(h, body if isinstance(body, dict) else {})
    if not d:
        return 400, {"ok": False, "error": "缺 dir：要整理的资料目录"}
    if not Path(d).is_dir():
        return 400, {"ok": False, "error": "目录不存在：%s" % d}
    try:
        from utils.vault_candidates import build_candidates
        built = build_candidates(d)
        rows = built.get("candidates") or []
        limit = int((body or {}).get("limit") or 0) if isinstance(body, dict) else 0
        if limit > 0:
            built["candidates"] = rows[:limit]
            built["truncated"] = max(0, len(rows) - limit)
        return 200, {"ok": True, "result": built}
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": "%s: %s" % (type(e).__name__, str(e)[:200])}


def handle_vault_export(h, body):
    """`POST /vault/export {dir, mode?, out?, write:true}` —— 候选词条落地。

    默认 dry_run；只有 `write: true` 且 GUI 双因子才真写。
    """
    body = body if isinstance(body, dict) else {}
    d = _dir_of(h, body)
    if not d:
        return 400, {"ok": False, "error": "缺 dir：要整理的资料目录"}
    if not Path(d).is_dir():
        return 400, {"ok": False, "error": "目录不存在：%s" % d}
    write = body.get("write") is True
    if write:
        from utils.agent_guard import is_trusted_gui
        if not is_trusted_gui(getattr(h, "headers", None) or {}):
            try:
                api._log_audit("/vault/export", "POST", 403, source="agent",
                               detail="vault-export-denied")
            except Exception:                                  # noqa: BLE001
                pass
            return 403, {"ok": False,
                         "error": "把候选写到盘上只能在桌面端里做",
                         "hint": "可以先用 dry_run 预览；真正落盘由作者在界面点"}
    try:
        from utils.setting_export import resolve_target
        from utils.vault_candidates import write_candidates
        tgt = resolve_target(api.ROOT, mode=body.get("mode") or None,
                             out_dir=body.get("out") or None)
        res = write_candidates(d, tgt, dry_run=not write,
                               batch_size=int(body.get("batch_size") or 0))
        code = 200 if not res.get("error") else 400
        return code, {"ok": not res.get("error"), **res}
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": "%s: %s" % (type(e).__name__, str(e)[:200])}


def handle_vault_review_get(h, body=None):
    """`GET /vault/review?dir=…` —— 台账（待审 / 已通过 / 已驳回）。只读。"""
    d = _dir_of(h, body or {})
    if not d:
        return 400, {"ok": False, "error": "缺 dir：候选导出目录（台账在它下面）"}
    if not Path(d).is_dir():
        return 400, {"ok": False, "error": "目录不存在：%s" % d}
    try:
        from utils.vault_review import summary
        return 200, {"ok": True, "summary": summary(target_dir=d)}
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": "%s: %s" % (type(e).__name__, str(e)[:200])}


def handle_vault_review_set(h, body):
    """`POST /vault/review {dir, name, status}` —— 改一条状态。

    写台账 = 改作者对候选的裁决记录，要求 GUI 双因子（与写设定集同一档）。
    """
    from utils.agent_guard import is_trusted_gui
    if not is_trusted_gui(getattr(h, "headers", None) or {}):
        try:
            api._log_audit("/vault/review", "POST", 403, source="agent",
                           detail="vault-review-denied")
        except Exception:                                      # noqa: BLE001
            pass
        return 403, {"ok": False, "error": "改审核状态只能在桌面端里做",
                     "hint": "读清单（GET /vault/review）不受影响"}
    body = body if isinstance(body, dict) else {}
    d = _dir_of(h, body)
    if not d:
        return 400, {"ok": False, "error": "缺 dir：候选导出目录"}
    name = str(body.get("name") or "").strip()
    status = str(body.get("status") or "").strip()
    names = body.get("names")
    if not status:
        return 400, {"ok": False, "error": "要给 status（待审 / 已通过 / 已驳回）"}
    try:
        if isinstance(names, list) and names:
            # 整批：作者问卷 Q3=B，整批由界面二次确认后发过来。
            from utils.vault_review import set_status_many
            r = set_status_many(d, [str(x) for x in names], status)
            return (200 if r.get("ok") else 400), r
        if not name:
            return 400, {"ok": False, "error": "要同时给 name 与 status"}
        from utils.vault_review import set_status
        r = set_status(d, name, status)
        return (200 if r.get("ok") else 400), r
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": "%s: %s" % (type(e).__name__, str(e)[:200])}


def handle_vault_target(h, body=None):
    """`GET /vault/target` —— 现在会往哪个目录写（沙盒/导出目录）。

    界面要用它：审核清单在导出目录里，而界面只知道“源目录”。
    没有它就只能等一次成功的导出才知道目标路径（浏览器里点导出会 403，于是永远看不到清单）。
    """
    q = {}
    try:
        q = h._query() or {}
    except Exception:                                          # noqa: BLE001
        q = {}
    mode = (q.get("mode") or [""])[0] or None
    out = (q.get("out") or [""])[0] or None
    try:
        from utils.setting_export import resolve_target
        t = resolve_target(api.ROOT, mode=mode, out_dir=out)
        return 200, {"ok": True, "target": t}
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": "%s: %s" % (type(e).__name__, str(e)[:200])}


ROUTES = (
    ("GET", "/vault/plan", handle_vault_plan),
    ("GET", "/vault/target", handle_vault_target),
    ("POST", "/vault/candidates", handle_vault_candidates),
    ("POST", "/vault/export", handle_vault_export),
    ("GET", "/vault/review", handle_vault_review_get),
    ("POST", "/vault/review", handle_vault_review_set),
)
