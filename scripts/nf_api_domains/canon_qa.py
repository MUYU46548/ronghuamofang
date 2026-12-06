# -*- coding: utf-8 -*-
"""`/canon/ask`：考据问答（2026-12-06）。

| 方法 | 路径 | 干什么 |
|---|---|---|
| GET | `/canon/ask?q=问题` | 只答“这本书里写没写过”，带章/行/原句；没写就说没写 |
| GET | `/canon/entities[?chapter=N]` | 正文专名对账：正文在用、设定/素材/口径里却没有的名字 |

为什么单独一个域模块：这是**只读**通道，和 `/ask/*`（要作者作主的问题队列）不是一回事 ——
名字像、语义完全不同，混在一起最容易被后来的 Agent 当成同一个东西。
纪律：路径经 `api.ROOT`；本模块不写任何文件、不调模型。
"""
from __future__ import annotations


def handle_canon_ask(h):
    """`GET /canon/ask?q=...` —— 从本书文本取证后回答。"""
    import nf_api as api
    from utils.canon_qa import ask

    q = h._query()
    question = (q.get("q") or q.get("question") or [""])[0].strip()
    if not question:
        return 400, {"ok": False, "error": "q 必填（要问的那句话）"}
    data = ask(question, root=str(api.ROOT))
    data["ok"] = True
    return 200, data


def handle_canon_entities(h):
    """`GET /canon/entities?chapter=N` —— 正文专名对账（只读）。"""
    import nf_api as api
    from utils.canon_qa import entity_drift

    q = h._query()
    raw = (q.get("chapter") or [""])[0].strip()
    try:
        chapter = int(raw) if raw else None
    except (TypeError, ValueError):
        return 400, {"ok": False, "error": "chapter 必须是数字"}
    data = entity_drift(str(api.ROOT), chapter=chapter)
    data["ok"] = True
    return 200, data


ROUTES = (
    ("GET", "/canon/ask", handle_canon_ask),
    ("GET", "/canon/entities", handle_canon_entities),
)
