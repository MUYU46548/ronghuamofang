# -*- coding: utf-8 -*-
"""`/qa/*`：写作讨论问答（2026-12-30 · 问卷 1230 已拍板）。

端点（以本文件 `ROUTES` 为唯一事实来源；实现在 `utils/qa.py` / `utils/qa_ai.py`）：

| 方法 | 路径 | 干什么 | Agent 可调用 |
|---|---|---|---|
| GET  | `/qa/list`   | 列出一卷卷问答（可按 scope：book 本书 / general 总则） | ✅ 只读 |
| GET  | `/qa/read`   | 读一卷：题面 + 每题当前答案/历史 + summary 计数 | ✅ 只读 |
| POST | `/qa/generate` | **让 AI 出题**（读讨论/设定/大纲/规格书/总则；带出处；耗 token） | 需 spend 授权（MONEY） |
| POST | `/qa/repose`   | 为一道题重摆一版（再摆几个 / 撕题反问后重出；耗 token） | 需 spend 授权（MONEY） |
| POST | `/qa/answer`   | **作者六态作答**（pick/amend/reject/askback/skip/self）；写记录 | ❌ 403（GUI 双因子） |
| POST | `/qa/merge`    | **并进书级讨论定稿 / 并进规格书**（只取 pick/amend；作者本人点） | ❌ 403（GUI 双因子） |

## 边界

- 数据只落墨坊自己的 `data/qa/`（本书，随书归档）与 `data/preferences/`（总则，跨书）；
  **不读不写方寸 task-data**，不调方寸工具；
- `/qa/answer` 与 `/qa/merge` 是作者动作（与 `/discuss/decide`、`/judge/...` 同族）：
  在 `agent_guard.FORBIDDEN_IN_AGENT_MODE` 里 + 端点内 `agent_guard.gui_refusal` 双因子；
- `/qa/generate` 与 `/qa/repose` 会真调模型：在 `agent_guard.MONEY_ENDPOINTS` 与
  `nf_api.NEEDS_MODEL_ENDPOINTS` 里（外部 Agent 走花销授权；self 引擎前置拒）；
- 路径一律经 `api.ROOT`（`--root` 场景下不许读错书）。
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


def _body_scope(body):
    return str((body or {}).get("scope") or "book").strip().lower() or "book"


def _gui_only(h, what):
    from utils import agent_guard
    code, why = agent_guard.gui_refusal(h.headers)
    if code is not None:
        return 403, {"ok": False, "code": code, "error": "%s被拒：%s" % (what, why)}
    return None


def _map_qa_error(e):
    from utils import qa
    code = getattr(e, "code", "")
    if code in ("not_found", "no_question"):
        return 404, {"ok": False, "code": code, "error": str(e)}
    return 400, {"ok": False, "code": code or "bad_request", "error": str(e)}


def _load_cfg():
    try:
        cfg, _proj = api.load_all()
        return cfg, ""
    except Exception as e:                                     # noqa: BLE001
        return None, "读配置失败（%s: %s）" % (type(e).__name__, str(e)[:160])


def _client_for_qa(cfg):
    try:
        return api._client_for_env(cfg, "default"), ""
    except Exception as e:                                     # noqa: BLE001
        return None, "模型客户端不可用（%s: %s）" % (type(e).__name__, str(e)[:180])


def handle_qa_list(h):
    """`GET /qa/list[?scope=book|general]` —— 列出一卷卷问答（只读）。"""
    from utils import qa
    scope = _qs(h, "scope", "book") or "book"
    try:
        decks = qa.list_decks(str(api.ROOT), scope)
    except qa.QaError as e:
        return _map_qa_error(e)
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": "%s: %s" % (type(e).__name__, str(e)[:200])}
    return 200, {"ok": True, "scope": scope, "count": len(decks), "decks": decks}


def handle_qa_read(h):
    """`GET /qa/read?scope=book&deck=<id>` —— 一卷的题面 + 答案/历史 + summary。"""
    from utils import qa
    deck = _qs(h, "deck")
    if not deck:
        return _bad("deck 必填（一串同 /qa/list 里的编号）")
    scope = _qs(h, "scope", "book") or "book"
    try:
        data = qa.read_deck(str(api.ROOT), scope, deck)
    except qa.QaError as e:
        return _map_qa_error(e)
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": "%s: %s" % (type(e).__name__, str(e)[:200])}
    return 200, {"ok": True, "scope": scope, **data}


def handle_qa_generate(h, body):
    """`POST /qa/generate {scope?, mode?, count?, topic?}` —— 让 AI 出题（耗 token）。"""
    from utils import qa, qa_ai
    body = body if isinstance(body, dict) else {}
    try:
        scope = qa.check_scope(_body_scope(body))
    except qa.QaError as e:
        return _map_qa_error(e)
    mode = str(body.get("mode") or "batch").strip().lower() or "batch"
    if mode not in qa.MODES:
        return _bad("mode 只能是 batch（按卷批量）或 step（逐题）")
    raw_count = body.get("count")
    if raw_count in (None, ""):
        raw_count = 20
    try:
        count = int(raw_count)
    except (TypeError, ValueError):
        return _bad("count 必须是整数（1–%d）" % qa.MAX_QUESTIONS)
    if count < 1 or count > qa.MAX_QUESTIONS:
        return _bad("count 必须在 1–%d 之间（想要几百题就多出几卷累计）" % qa.MAX_QUESTIONS)
    topic = str(body.get("topic") or "").strip()
    cfg, err = _load_cfg()
    if cfg is None and err:
        return 500, {"ok": False, "error": err}
    client, err = _client_for_qa(cfg)
    if client is None:
        return 400, {"ok": False, "error": err}
    try:
        res = qa_ai.generate_deck(str(api.ROOT), scope, count=count, mode=mode,
                                  topic=topic, client=client)
    except qa_ai.QaAIError as e:
        status = 422 if e.kind in ("invalid_output", "empty", "bad_request") else 502
        return status, {"ok": False, "code": e.kind, "error": str(e), "issues": e.issues}
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": "%s: %s" % (type(e).__name__, str(e)[:200])}
    return 200, {"ok": True, "scope": scope, "mode": mode, **res}


def handle_qa_repose(h, body):
    """`POST /qa/repose {scope?, deck, qid, tip?}` —— 重摆该题一版（耗 token）。"""
    from utils import qa, qa_ai
    body = body if isinstance(body, dict) else {}
    try:
        scope = qa.check_scope(_body_scope(body))
    except qa.QaError as e:
        return _map_qa_error(e)
    deck = str(body.get("deck") or "").strip()
    qid = str(body.get("qid") or "").strip()
    if not deck or not qid:
        return _bad("deck 与 qid 必填")
    tip = str(body.get("tip") or body.get("reason") or "").strip()
    cfg, err = _load_cfg()
    if cfg is None and err:
        return 500, {"ok": False, "error": err}
    client, err = _client_for_qa(cfg)
    if client is None:
        return 400, {"ok": False, "error": err}
    try:
        res = qa_ai.repose_question(str(api.ROOT), scope, deck, qid, tip, client=client)
    except qa.QaError as e:
        return _map_qa_error(e)
    except qa_ai.QaAIError as e:
        status = 422 if e.kind in ("invalid_output", "empty", "bad_request") else 502
        return status, {"ok": False, "code": e.kind, "error": str(e), "issues": e.issues}
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": "%s: %s" % (type(e).__name__, str(e)[:200])}
    return 200, {"ok": True, "scope": scope, **res}


def handle_qa_answer(h, body):
    """`POST /qa/answer {scope?, deck, qid, kind, k?, text?, reason?}` —— 作者六态作答（GUI 双因子）。"""
    from utils import qa
    refused = _gui_only(h, "问答作答")
    if refused:
        return refused
    body = body if isinstance(body, dict) else {}
    deck = str(body.get("deck") or "").strip()
    qid = str(body.get("qid") or "").strip()
    if not deck or not qid:
        return _bad("deck、qid 必填")
    try:
        res = qa.answer(str(api.ROOT), _body_scope(body), deck, qid,
                        kind=body.get("kind") or "",
                        k=body.get("k") or "",
                        text=body.get("text") or "",
                        reason=body.get("reason") or "")
    except qa.QaError as e:
        return _map_qa_error(e)
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": "%s: %s" % (type(e).__name__, str(e)[:200])}
    try:
        full = qa.read_deck(str(api.ROOT), res.get("scope") or _body_scope(body),
                            res.get("deck") or deck)
        res["summary"] = full["summary"]
    except Exception:                                          # noqa: BLE001
        pass
    return 200, res


def handle_qa_merge(h, body):
    """`POST /qa/merge {scope=book, deck, target=discuss|spec}` —— 并进书级讨论定稿 / 规格书（GUI 双因子）。"""
    from utils import qa
    refused = _gui_only(h, "问答并进")
    if refused:
        return refused
    body = body if isinstance(body, dict) else {}
    deck = str(body.get("deck") or "").strip()
    if not deck:
        return _bad("deck 必填")
    target = str(body.get("target") or "discuss").strip().lower() or "discuss"
    try:
        res = qa.merge_deck(str(api.ROOT), _body_scope(body), deck, target=target)
    except qa.QaError as e:
        return _map_qa_error(e)
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": "%s: %s" % (type(e).__name__, str(e)[:200])}
    return 200, res


ROUTES = (
    ("GET", "/qa/list", handle_qa_list),
    ("GET", "/qa/read", handle_qa_read),
    ("POST", "/qa/generate", handle_qa_generate),
    ("POST", "/qa/repose", handle_qa_repose),
    ("POST", "/qa/answer", handle_qa_answer),
    ("POST", "/qa/merge", handle_qa_merge),
)
