# -*- coding: utf-8 -*-
"""开卷前体检域（2026-12-22，12-13 报告卡 6）。

只读：
  GET /volume_health              → 可体检的卷清单（volumes / cards_exists）
  GET /volume_health?volume=1     → 该卷的体检结果（?start_chapter=N 可显式指定起点章）

不写任何文件、不调模型。问题原因与判定逻辑全部在 `utils.volume_health`。
"""
from __future__ import annotations

from pathlib import Path


def _root():
    import nf_api as api
    return Path(api.ROOT)


def _bad(msg):
    return 400, {"ok": False, "error": str(msg)}


def handle_volume_health(h):
    """`GET /volume_health[?volume=&start_chapter=]`（只读）。"""
    try:
        from utils import volume_health as vh
        q = h._query() if hasattr(h, "_query") else {}
        vol = str((q.get("volume") or [""])[0]).strip()
        if not vol:
            return 200, {"ok": True, **vh.list_volumes(_root())}
        start_chapter = (q.get("start_chapter") or [""])[0]
        if start_chapter not in (None, ""):
            try:
                start_chapter = int(start_chapter)
            except (TypeError, ValueError):
                return _bad("start_chapter 必须是从 1 开始的整数")
        else:
            start_chapter = None
        data = vh.check_volume(_root(), volume=vol, start_chapter=start_chapter)
        return 200, {"ok": True, **data}
    except Exception as e:                                   # noqa: BLE001
        from utils import volume_health as vh
        if isinstance(e, vh.HealthError):
            return _bad(e)
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


ROUTES = (
    ("GET", "/volume_health", handle_volume_health),
)
