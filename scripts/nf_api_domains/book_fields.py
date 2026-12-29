# -*- coding: utf-8 -*-
"""`/config/book_fields`：书名 / 题材 / 章数 随时可改（2026-12-06）。

作者原话：“书名都不是那么容易能定下来的（别告诉我现在连书名都是一次性写死根本改不了）。”

实测：改书名的入口只有首启初始化向导（`POST /project/init`），
`set_book_fields` 虽然支持 `name/genre/chapters`，但**没有任何端点/界面调它** ——
等于一次性写死，而且跳过初始化时界面上那句“可在设置 → 项目里补填”是**假的**。

| 方法 | 路径 | 干什么 |
|---|---|---|
| GET  | `/config/book_fields` | 读当前 book 块（name/genre/chapters/target_words/form/author） |
| POST | `/config/book_fields` | 定向改写（保注释 + 备份 + 回读校验） |

纪律：写走 `utils.project_config.set_book_fields`（按行替换，不整份 dump）。
"""
from __future__ import annotations

EDITABLE = ("name", "genre", "chapters", "target_words", "author", "form", "style",
            "watermark_text")


def _cur(root):
    from pathlib import Path
    from utils.config_io import load_config_yaml
    try:
        data = load_config_yaml(str(Path(root) / "config" / "project.yaml"), default={}) or {}
    except Exception:                                          # noqa: BLE001
        data = {}
    book = data.get("book") if isinstance(data.get("book"), dict) else {}
    return {k: book.get(k) for k in EDITABLE}, bool(book)


def handle_book_fields_get(h):
    import nf_api as api
    cur, ok = _cur(api.ROOT)
    return 200, {
        "ok": True,
        "current": cur,
        "editable": list(EDITABLE),
        "path": "config/project.yaml",
        "note": ("书名/题材/章数随时可改，下一轮运行生效；改的是 project.yaml 的 book 块，"
                 "注释与其它字段原样保留（写前自动备份到 config/history/）。"),
    }


def handle_book_fields_set(h, body):
    import nf_api as api
    from utils.project_config import set_book_fields

    body = body if isinstance(body, dict) else {}
    unknown = [k for k in body if k not in EDITABLE]
    if unknown:
        return 400, {"ok": False, "error": "不支持的字段：%s（可改：%s）"
                     % ("、".join(unknown), "、".join(EDITABLE))}
    fields = {k: body[k] for k in body if body[k] is not None}
    if not fields:
        return 400, {"ok": False, "error": "没有要改的字段"}
    ok, msg = set_book_fields(fields, root=str(api.ROOT))
    if not ok:
        return 400, {"ok": False, "error": msg}
    cur, _ = _cur(api.ROOT)
    return 200, {"ok": True, "message": msg, "current": cur,
                 "note": "下一轮运行生效；已完成的章节/产物不受影响。"}


ROUTES = (
    ("GET", "/config/book_fields", handle_book_fields_get),
    ("POST", "/config/book_fields", handle_book_fields_set),
)
