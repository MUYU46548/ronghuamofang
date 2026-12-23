# -*- coding: utf-8 -*-
"""章后检查域（2026-12-23，第十三批接线：12-13 报告卡 4）。

只读：
  GET  /chapter_check/options?chapter=N → 可勾选的检查资料（规则全字段 + 未作废状态变化）
  POST /chapter_check/run               → 开始一次只读检查（单轮模型 → 后台 job）

`POST /chapter_check/run` 的 body：`{chapter, selection, revision_id?}`，
`selection` 形如 `{"world_rules": ["rule:..."], "item_ownership": [],
"relationship_state": [], "mental_state": []}`（只收作者勾选的编号）。

语义全部在 `utils.chapter_check`：
- 先固定章节版本（没有快照时钉一张到 `data/state/evidence_revisions/`），
- 只把勾选的规则/记录送进提示词，模型返回的坏引文/错来源逐条丢弃并计数，
- 结果只回给作者阅读：**不写正文、设定、章后记录**；是否入账由作者另走章后记录面板。

这里不新增模型调用通道：复用 `api._client_for_env`（真实模式 → make_client；
`NF_API_ALLOW_FAKE=1` → FakeClient）与既有 `api.start_job` / `/jobs/{id}` 轮询；
失败时 job.result 是给作者看的一句话。
"""
from __future__ import annotations

from pathlib import Path


def _root():
    import nf_api as api
    return Path(api.ROOT)


def _bad(msg):
    return 400, {"ok": False, "error": str(msg)}


def _body(body):
    return body if isinstance(body, dict) else {}


def handle_chapter_check_options(h):
    """`GET /chapter_check/options?chapter=N`（只读、零 token）。"""
    try:
        from utils import chapter_check as cc
        q = h._query() if hasattr(h, "_query") else {}
        raw = (q.get("chapter") or [""])[0]
        data = cc.list_options(_root(), chapter=raw)
        return 200, {"ok": True, **data}
    except Exception as e:                                   # noqa: BLE001
        from utils import chapter_check as cc
        if isinstance(e, cc.CheckError):
            return _bad(e)
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_chapter_check_run(h, body):
    """`POST /chapter_check/run`（一次模型调用；返回 job_id，结果在 /jobs/{id}）。"""
    try:
        from utils import chapter_check as cc
        import nf_api as api
        b = _body(body)
        chapter = b.get("chapter")
        selection = b.get("selection")
        revision_id = b.get("revision_id")
        root = _root()
        # 先同步校验并固定版本：坏输入 / 没勾资料 / 没正文 → 当场 400，不建 job。
        cc.build_request(root, chapter, selection, revision_id)
        cfg, _proj = api.load_all()
        client = api._client_for_env(cfg, "checker")

        def _fn():
            ok, msg, payload = cc.run_check(
                root, chapter, selection, revision_id=revision_id,
                client=client, cfg=cfg)
            if not ok:
                return False, msg
            return True, payload
    except Exception as e:                                   # noqa: BLE001
        from utils import chapter_check as cc
        if isinstance(e, cc.CheckError):
            return _bad(e)
        return _bad("%s: %s" % (type(e).__name__, str(e)[:200]))

    jid, err = api.start_job("chapter_check", _fn)
    if err:
        return 409, {"ok": False, "error": err}
    return 202, {
        "ok": True, "job_id": jid, "message": "已开始章后检查（一次模型调用；只读）",
    }


ROUTES = (
    ("GET", "/chapter_check/options", handle_chapter_check_options),
    ("POST", "/chapter_check/run", handle_chapter_check_run),
)
