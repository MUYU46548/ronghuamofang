# -*- coding: utf-8 -*-
"""`/rewrite/audit`：改稿前后对比（2026-12-06，只读）。

| 方法 | 路径 | 干什么 |
|---|---|---|
| GET | `/rewrite/audit?before=相对路径&after=相对路径[&name=]` | 对比两稿，给出“哪里/为什么/怎么重写” |
| GET | `/rewrite/audit?series=相对路径[&name=]` | 过程稿目录：逐轮对比 + 回退识别 |

两条硬边界（不是可选项）：

1. **只读**：不写任何文件、不调模型；
2. **只在工作区里读**：路径先解析成绝对路径，必须落在 `api.ROOT` 之内 ——
   否则这个端点就成了“随便读本机任意文件”的后门（它是给界面用，不是文件浏览器）。
"""
from __future__ import annotations

from pathlib import Path


def _safe_path(api, raw):
    """把用户给的路径解析到工作区内；越界返回 None。"""
    p = Path(str(raw or "").strip())
    if not str(p):
        return None
    if not p.is_absolute():
        p = Path(api.ROOT) / p
    try:
        p = p.resolve()
        root = Path(api.ROOT).resolve()
        p.relative_to(root)
    except (ValueError, OSError):
        return None
    return p


def handle_rewrite_audit(h):
    """`GET /rewrite/audit?before=...&after=...` —— 只看工作区内的稿。"""
    import nf_api as api
    from utils.rewrite_audit import audit, audit_series, read_source

    q = h._query()
    before_raw = (q.get("before") or [""])[0]
    after_raw = (q.get("after") or [""])[0]
    series_raw = (q.get("series") or [""])[0]
    name = (q.get("name") or [""])[0]
    if str(series_raw).strip():
        sp = _safe_path(api, series_raw)
        if sp is None or not sp.is_dir():
            return 400, {"ok": False,
                         "error": "series 必须是工作区内的过程稿目录（越界不读）"}
        try:
            data = audit_series(str(sp), name=str(name or ""))
        except ValueError as exc:
            return 400, {"ok": False, "error": str(exc)}
        return 200, data
    if not str(before_raw).strip() or not str(after_raw).strip():
        return 400, {"ok": False, "error": "before 与 after 都要给（相对工作区的路径，文件或目录）"}

    before = _safe_path(api, before_raw)
    after = _safe_path(api, after_raw)
    if before is None or after is None:
        return 400, {"ok": False,
                     "error": "路径必须在工作区内（%s）；越界不读。" % api.ROOT}
    try:
        btext, bfiles = read_source(str(before))
        atext, afiles = read_source(str(after))
    except ValueError as exc:
        return 400, {"ok": False, "error": str(exc)}
    data = audit(btext, atext, name=str(name or ""))
    data["files"] = {"before": bfiles, "after": afiles}
    return 200, data


ROUTES = (
    ("GET", "/rewrite/audit", handle_rewrite_audit),
)
