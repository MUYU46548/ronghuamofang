# -*- coding: utf-8 -*-
"""成品回写域（2026-12-27）：成品 Word → 清单放行 → 三栏审稿 → 库内沙盒。

协议与其它域一致：`handle_*(h, body)` 返回 `(status, payload)`，不碰 socket。

## 两道闸的落点

- **清单放行**（`/writeback/release`）、**改清单**（`/writeback/list/save`）、
  **改草稿**（`/writeback/draft/save`）、**通过/驳回**（`/writeback/review`）、
  **新增修订建议**（`/writeback/revision/add`）：都是人的动作，只认 GUI 双因子；
  同时在 `agent_guard.FORBIDDEN_IN_AGENT_MODE` 里再拦一道。
- **起批**（`/writeback/create`）会调模型（花钱），但不替用户签字；它靠
  agent 模式的“花销闸”（`MONEY_ENDPOINTS`）管额度，GUI 来源不受限。

## 只读侧

`/writeback/preview`、`/writeback/state`、`/writeback/queue`、`/writeback/vault/*` 全部只读
（`vault/*` 只读库文件，跳过库外 / 隐藏 / 模板 / 沙盒）。
`preview` 只检路径（不写盘、不调模型）：给向导显示“选中文件有哪几章、目录里有几份模板、
库里已有多少词条、通过后沙盒落在哪”。
"""

import nf_api as api


def _wb():
    from utils import setting_writeback as mod
    return mod


def _body(body):
    return body if isinstance(body, dict) else {}


def _gui_gate(h, what):
    """人工闸：只认桌面端 GUI 双因子。返回 (status, payload) 或 None。"""
    from utils import agent_guard
    code, why = agent_guard.gui_refusal(h.headers)
    if code is not None:
        return 403, {"ok": False, "code": code,
                     "error": "%s被拒：%s" % (what, why)}
    return None


def _error(prefix, e):
    name = type(e).__name__
    return {"ok": False, "error": "%s：%s: %s" % (prefix, name, str(e)[:300])}


def _client(cfg):
    return api._client_for_env(cfg, "default")


# ---------------------------------------------------------------- GET（只读）

def handle_writeback_state(h):
    q = h._query()
    batch = str((q.get("batch") or [""])[0] or "").strip()
    try:
        return 200, _wb().state(api.ROOT, batch)
    except Exception as e:                                  # noqa: BLE001
        return 400, _error("读不了成品回写状态", e)


def handle_writeback_preview(h):
    """起批前的只读路径预检（不写盘 / 不调模型）。"""
    q = h._query()

    def one(key):
        return str((q.get(key) or [""])[0] or "").strip()

    try:
        return 200, _wb().preview_batch_inputs(
            api.ROOT,
            docx_path=one("docx_path"),
            template_dir=one("template_dir"),
            vault=one("vault"),
            sandbox_subdir=one("sandbox_subdir"),
            book_name=one("book_name"),
        )
    except Exception as e:                                  # noqa: BLE001
        return 400, _error("路径预检失败", e)


def handle_writeback_queue(h):
    q = h._query()
    batch = str((q.get("batch") or [""])[0] or "").strip()
    if not batch:
        return 400, {"ok": False, "error": "batch 必填"}
    try:
        return 200, {"ok": True, **_wb().queue_view(api.ROOT, batch)}
    except Exception as e:                                  # noqa: BLE001
        return 400, _error("读不了审稿队列", e)


def handle_writeback_vault_ref(h):
    q = h._query()
    batch = str((q.get("batch") or [""])[0] or "").strip()
    item = str((q.get("item") or [""])[0] or "").strip()
    if not batch:
        return 400, {"ok": False, "error": "batch 必填"}
    try:
        return 200, _wb().vault_reference(api.ROOT, batch, item)
    except Exception as e:                                  # noqa: BLE001
        return 400, _error("读不了库内参考", e)


def handle_writeback_vault_search(h):
    q = h._query()
    batch = str((q.get("batch") or [""])[0] or "").strip()
    word = str((q.get("q") or [""])[0] or "").strip()
    if not batch:
        return 400, {"ok": False, "error": "batch 必填"}
    try:
        return 200, _wb().vault_search(api.ROOT, batch, word)
    except Exception as e:                                  # noqa: BLE001
        return 400, _error("搜索失败", e)


def handle_writeback_vault_page(h):
    q = h._query()
    batch = str((q.get("batch") or [""])[0] or "").strip()
    path = str((q.get("path") or [""])[0] or "").strip()
    if not batch or not path:
        return 400, {"ok": False, "error": "batch 与 path 必填"}
    try:
        return 200, _wb().vault_page(api.ROOT, batch, path)
    except Exception as e:                                  # noqa: BLE001
        return 400, _error("读不了库内这一页", e)


def handle_writeback_vault_resolve(h):
    q = h._query()
    batch = str((q.get("batch") or [""])[0] or "").strip()
    target = str((q.get("target") or [""])[0] or "").strip()
    if not batch or not target:
        return 400, {"ok": False, "error": "batch 与 target 必填"}
    try:
        return 200, _wb().vault_resolve(api.ROOT, batch, target)
    except Exception as e:                                  # noqa: BLE001
        return 400, _error("解析不了库内链接", e)


# ---------------------------------------------------------------- POST（写）

def handle_writeback_create(h, body):
    body = _body(body)
    docx_path = str(body.get("docx_path") or "").strip()
    template_dir = str(body.get("template_dir") or "").strip()
    book_name = str(body.get("book_name") or "").strip()
    vault = str(body.get("vault") or "").strip()
    sandbox_subdir = str(body.get("sandbox_subdir") or "").strip()
    if not docx_path:
        return 400, {"ok": False, "error": "docx_path 必填（成品 Word 路径）"}
    if not template_dir:
        return 400, {"ok": False, "error": "template_dir 必填（模板目录）"}
    if not vault:
        return 400, {"ok": False, "error": "vault 必填（知识库根目录）"}
    try:
        cfg, _ = api.load_all()
        client = _client(cfg)
        m = _wb().create_batch(api.ROOT, docx_path, template_dir, book_name=book_name,
                               vault=vault, sandbox_subdir=sandbox_subdir, client=client)
        return 200, {"ok": True, "batch": _wb().batch_view(api.ROOT, m["batch_id"])}
    except Exception as e:                                  # noqa: BLE001
        return 400, _error("起批失败", e)


def handle_writeback_save_list(h, body):
    gate = _gui_gate(h, "改清单")
    if gate:
        return gate
    body = _body(body)
    batch = str(body.get("batch_id") or "").strip()
    changes = body.get("changes")
    if not batch:
        return 400, {"ok": False, "error": "batch_id 必填"}
    if not isinstance(changes, list):
        return 400, {"ok": False, "error": "changes 必须是列表"}
    try:
        m = _wb().save_list(api.ROOT, batch, changes)
        return 200, {"ok": True, "batch": _wb().batch_view(api.ROOT, m["batch_id"])}
    except Exception as e:                                  # noqa: BLE001
        return 400, _error("改清单失败", e)


def handle_writeback_release(h, body):
    gate = _gui_gate(h, "放行清单")
    if gate:
        return gate
    body = _body(body)
    batch = str(body.get("batch_id") or "").strip()
    if not batch:
        return 400, {"ok": False, "error": "batch_id 必填"}
    try:
        cfg, _ = api.load_all()
        client = _client(cfg)
        m = _wb().release_batch(api.ROOT, batch, client=client)
        return 200, {"ok": True, "batch": _wb().batch_view(api.ROOT, m["batch_id"])}
    except Exception as e:                                  # noqa: BLE001
        return 400, _error("放行失败", e)


def handle_writeback_save_draft(h, body):
    gate = _gui_gate(h, "改草稿")
    if gate:
        return gate
    body = _body(body)
    batch = str(body.get("batch_id") or "").strip()
    item = str(body.get("item_id") or "").strip()
    text = body.get("text")
    if not batch or not item:
        return 400, {"ok": False, "error": "batch_id 与 item_id 必填"}
    if not isinstance(text, str):
        return 400, {"ok": False, "error": "text 必须是字符串"}
    try:
        res = _wb().save_draft(api.ROOT, batch, item, text)
        return 200, res
    except Exception as e:                                  # noqa: BLE001
        return 400, _error("保存草稿失败", e)


def handle_writeback_review(h, body):
    gate = _gui_gate(h, "审核")
    if gate:
        return gate
    body = _body(body)
    batch = str(body.get("batch_id") or "").strip()
    item = str(body.get("item_id") or "").strip()
    action = str(body.get("action") or "").strip().lower()
    note = str(body.get("note") or "")
    if not batch or not item:
        return 400, {"ok": False, "error": "batch_id 与 item_id 必填"}
    try:
        res = _wb().review_item(api.ROOT, batch, item, action, note=note)
        return 200, res
    except Exception as e:                                  # noqa: BLE001
        return 400, _error("审核失败", e)


def handle_writeback_revision_add(h, body):
    gate = _gui_gate(h, "新增修订建议")
    if gate:
        return gate
    body = _body(body)
    batch = str(body.get("batch_id") or "").strip()
    if not batch:
        return 400, {"ok": False, "error": "batch_id 必填"}
    try:
        item = _wb().add_revision(
            api.ROOT, batch,
            target_file=str(body.get("target_file") or ""),
            before=str(body.get("before") or ""),
            after=str(body.get("after") or ""),
            reason=str(body.get("reason") or ""),
            source=str(body.get("source") or ""),
            name=str(body.get("name") or ""),
        )
        return 200, {"ok": True, "item": item,
                     "batch": _wb().batch_view(api.ROOT, batch)}
    except Exception as e:                                  # noqa: BLE001
        return 400, _error("新增修订建议失败", e)


ROUTES = (
    ("GET", "/writeback/preview", handle_writeback_preview),
    ("GET", "/writeback/state", handle_writeback_state),
    ("GET", "/writeback/queue", handle_writeback_queue),
    ("GET", "/writeback/vault/reference", handle_writeback_vault_ref),
    ("GET", "/writeback/vault/search", handle_writeback_vault_search),
    ("GET", "/writeback/vault/page", handle_writeback_vault_page),
    ("GET", "/writeback/vault/resolve", handle_writeback_vault_resolve),
    ("POST", "/writeback/create", handle_writeback_create),
    ("POST", "/writeback/list/save", handle_writeback_save_list),
    ("POST", "/writeback/release", handle_writeback_release),
    ("POST", "/writeback/draft/save", handle_writeback_save_draft),
    ("POST", "/writeback/review", handle_writeback_review),
    ("POST", "/writeback/revision/add", handle_writeback_revision_add),
)
