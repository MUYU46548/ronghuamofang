# -*- coding: utf-8 -*-
"""批评账（critique ledger）的 API 域模块（2026-12-22，问卷 S1=B）。

读写 `data/critique/nodes.jsonl`（`utils.critique_map`）；四账合并注入见
`utils.ledger_merge`。权限边界只有一条：

- **作者动作**（记问题 / 定现行 / 否掉 / 取代）走 `_gui_only`（GUI 双因子），
  且进 `agent_guard.FORBIDDEN_IN_AGENT_MODE`；外部 Agent 不能代签。
- **AI 可做**（提 position / 写 argument）由服务端按来源决定 `by`：
  可信 GUI 写 `author`，其余一律 `ai`；请求体里的 `by` 不采用。
- 读侧（map / prompt）不设闸。
"""
import nf_api as api


def _gui(h, what):
    from nf_api_domains.project import _gui_only
    return _gui_only(h, what)


def _by(h):
    """服务端定签名：只有可信 GUI 才算作者，其余一律 ai。"""
    from utils.gui_guard import is_trusted_gui
    return "author" if is_trusted_gui(h) else "ai"


def _book():
    from utils import ledger_merge as LM
    return LM.current_book_name(api.ROOT)


def _chapter_value(raw):
    if raw in (None, ""):
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        return str(raw)


def handle_critique_map(h):
    """GET /critique/map —— 树 + 健康 + 当前书。"""
    try:
        from utils import critique_map as CM
        rows = CM.tree(str(api.ROOT))
        issues = []
        for iss in rows:
            a = iss.get("anchor") or {}
            positions = []
            for p in iss.get("positions") or []:
                pa = p.get("anchor") or {}
                positions.append({
                    "id": p["id"], "text": p.get("text") or "",
                    "status": p.get("status") or "open",
                    "scope": p.get("scope") or iss.get("scope") or "book",
                    "book": pa.get("book") or "",
                    "chapter": pa.get("chapter"),
                    "term": pa.get("term") or "",
                    "quote": pa.get("quote") or "",
                    "version": p.get("version") or 1,
                    "args": [{"text": x.get("text") or "",
                              "stance": x.get("stance") or "con"}
                             for x in (p.get("arguments") or [])],
                })
            issues.append({
                "id": iss["id"], "text": iss.get("text") or "",
                "depth": iss.get("depth") or "surface",
                "status": iss.get("status") or "open",
                "scope": iss.get("scope") or "book",
                "by": iss.get("by") or "",
                "book": a.get("book") or "",
                "chapter": a.get("chapter"),
                "term": a.get("term") or "",
                "quote": a.get("quote") or "",
                "parent": iss.get("parent") or "",
                "positions": positions,
            })
        d = CM.doctor(str(api.ROOT))
        sig = CM.signature(str(api.ROOT))
        return 200, {
            "ok": True, "issues": issues, "book": _book(),
            "health": {"ok": d["ok"], "problems": d["problems"]},
            "stats": CM.stats(str(api.ROOT)),
            "signature": sig,
            "undo": CM.undo_history(str(api.ROOT), 1),
        }
    except Exception as e:                                      # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_critique_prompt(h):
    """GET /critique/prompt?budget=1200 —— 看将要注入的四账合并块（只读）。"""
    from urllib.parse import parse_qs, urlparse
    from utils import ledger_merge as LM
    q = parse_qs(urlparse(getattr(h, "path", "") or "").query)
    try:
        budget = int((q.get("budget") or ["1200"])[0])
    except ValueError:
        budget = 1200
    chapter = None
    if q.get("chapter"):
        chapter = _chapter_value(q["chapter"][0])
    try:
        text = LM.build_block(str(api.ROOT), chapter, book=_book(),
                              max_chars=max(200, min(budget, 8000)))
        return 200, {"ok": True, "text": text, "book": _book()}
    except Exception as e:                                      # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_critique_map_html(h):
    """GET /critique/map_html —— 只读批评地图快照（自包含 HTML）。

    地图是给作者看的只读视图，不产生状态事件，也不替代上面的列表。
    """
    try:
        from utils import critique_map_viz as VIZ
        from urllib.parse import parse_qs, urlparse
        q = parse_qs(urlparse(getattr(h, "path", "") or "").query)
        dark = (q.get("dark") or ["0"])[0] in ("1", "true", "yes")
        return 200, {"ok": True, "html": VIZ.build_html(str(api.ROOT), dark=dark)}
    except Exception as e:                                      # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_critique_anchors(h):
    """GET /critique/anchors —— 只读复查原句锚点是否还在正文里（路线 C）。

    不在生成/写作的同步路径里跑：面板打开或作者点“复查原句”时现查。
    """
    try:
        from utils import critique_map as CM
        books = api.ROOT / "data" / "books"
        res = CM.verify_anchors(str(api.ROOT), books_dir=str(books))
        # 注意：verify_anchors 的 `ok` 是“命中条数”，不能拿来当布尔；
        # HTTP 壳用 `ok=True` 表示接口成功，命中条数改名 `ok_count`。
        out = {"ok": True}
        for k, v in res.items():
            out["ok_count" if k == "ok" else k] = v
        return 200, out
    except Exception as e:                                      # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_critique_requote(h, body):
    """POST /critique/requote —— 作者换一条写法的原文锚点（GUI-only）。"""
    guard = _gui(h, "换批评的原文锚点")
    if guard:
        return guard
    from utils import critique_map as CM
    body = body if isinstance(body, dict) else {}
    try:
        ev = CM.requote(str(api.ROOT), str(body.get("position") or ""),
                        str(body.get("quote") or ""),
                        _chapter_value(body.get("chapter")), by="author")
        return 200, {"ok": True, "id": ev["id"]}
    except ValueError as e:
        return 400, {"ok": False, "error": str(e)}
    except Exception as e:                                      # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_critique_issue(h, body):
    """POST /critique/issue —— 作者记一条问题（GUI-only）。"""
    guard = _gui(h, "记批评问题")
    if guard:
        return guard
    from utils import critique_map as CM
    body = body if isinstance(body, dict) else {}
    try:
        e = CM.say(str(api.ROOT), str(body.get("text") or ""),
                   depth=body.get("depth") or "surface",
                   scope=body.get("scope") or "book",
                   chapter=_chapter_value(body.get("chapter")),
                   term=body.get("term") or "",
                   quote=body.get("quote") or "",
                   para_hash=body.get("para_hash") or "",
                   parent=body.get("parent") or "",
                   by="author", book=_book())
        return 200, {"ok": True, "id": e["id"]}
    except ValueError as e:
        return 400, {"ok": False, "error": str(e)}
    except Exception as e:                                      # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_critique_position(h, body):
    """POST /critique/position —— 提一个候选写法（Agent 可调，by=ai）。"""
    from utils import critique_map as CM
    body = body if isinstance(body, dict) else {}
    try:
        e = CM.propose(str(api.ROOT), str(body.get("issue") or ""),
                       str(body.get("text") or ""),
                       scope=body.get("scope") or None,
                       chapter=_chapter_value(body.get("chapter")),
                       term=body.get("term") or "",
                       quote=body.get("quote") or "",
                       para_hash=body.get("para_hash") or "",
                       by=_by(h))
        return 200, {"ok": True, "id": e["id"]}
    except ValueError as e:
        return 400, {"ok": False, "error": str(e)}
    except Exception as e:                                      # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_critique_argument(h, body):
    """POST /critique/argument —— 给写法写支持/反对（Agent 可调，by=ai）。"""
    from utils import critique_map as CM
    body = body if isinstance(body, dict) else {}
    try:
        e = CM.argue(str(api.ROOT), str(body.get("position") or ""),
                     str(body.get("text") or ""),
                     stance=body.get("stance") or "con", by=_by(h))
        return 200, {"ok": True, "id": e["id"]}
    except ValueError as e:
        return 400, {"ok": False, "error": str(e)}
    except Exception as e:                                      # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_critique_decide(h, body):
    """POST /critique/decide —— 作者定现行/否掉/改状态（GUI-only）。"""
    guard = _gui(h, "定批评的现行或否掉")
    if guard:
        return guard
    from utils import critique_map as CM
    body = body if isinstance(body, dict) else {}
    pid = str(body.get("position") or "")
    st = str(body.get("status") or "")
    try:
        if st == "accepted":
            nodes, _ = CM.load(str(api.ROOT))
            me = nodes.get(pid)
            if me and me.get("type") == "position":
                for n in nodes.values():
                    if (n["type"] == "position"
                            and n.get("issue") == me.get("issue")
                            and n.get("status") == "accepted"
                            and n["id"] != pid and not n.get("superseded_by")):
                        return 409, {
                            "ok": False, "code": "current_conflict",
                            "error": "这个问题已有一条现行说法，先让新的取代旧的",
                            "conflict": n["id"],
                        }
        CM.decide(str(api.ROOT), pid, st, by="author",
                  note=str(body.get("note") or ""))
        return 200, {"ok": True}
    except ValueError as e:
        return 400, {"ok": False, "error": str(e)}
    except Exception as e:                                      # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_critique_supersede(h, body):
    """POST /critique/supersede —— 作者让新写法取代旧的（GUI-only，双向链接）。"""
    guard = _gui(h, "让新写法取代旧的")
    if guard:
        return guard
    from utils import critique_map as CM
    body = body if isinstance(body, dict) else {}
    try:
        CM.supersede(str(api.ROOT), str(body.get("old") or ""),
                     str(body.get("new") or ""), by="author")
        return 200, {"ok": True}
    except ValueError as e:
        return 400, {"ok": False, "error": str(e)}
    except Exception as e:                                      # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


ROUTES = (
    ("GET", "/critique/map", handle_critique_map),
    ("GET", "/critique/map_html", handle_critique_map_html),
    ("GET", "/critique/anchors", handle_critique_anchors),
    ("GET", "/critique/prompt", handle_critique_prompt),
    ("POST", "/critique/requote", handle_critique_requote),
    ("POST", "/critique/issue", handle_critique_issue),
    ("POST", "/critique/position", handle_critique_position),
    ("POST", "/critique/argument", handle_critique_argument),
    ("POST", "/critique/decide", handle_critique_decide),
    ("POST", "/critique/supersede", handle_critique_supersede),
)
