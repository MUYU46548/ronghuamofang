# -*- coding: utf-8 -*-
"""素材 / 碎片 / 设定域（GET 读侧）：素材列表与读取、碎片列表与读取、设定读取。

## 边界

本模块只承载**读**端点（`do_GET` 侧）。同名路径的写端点（`/materials/save`、
`/scraps/delete`、`/setting/save` 等）留在 `do_POST`，其实现后续迁往
`materials_write.py` / `scraps_write.py`。读写分家是有意的：
写路径要遵守“破坏性操作先快照 + 显式 confirm”的红线，读路径不需要，
混在一个模块里容易让红线被稀释。

## 碎片目录

碎片目录由 `config/project.yaml` 的 `materials.scraps_dir` 决定
（默认 `materials/original_scraps`），经 `api.scraps_dir_path()` 解析。
自由命名是刻意的设计：用户随手写下的碎片不该被强制改名。

## 关于 /scraps/list 的“索引陈旧”标记

`data/setting/scraps_index.json` 里的 `content_fingerprint` 是**内容指纹**。
指纹不一致 → `index_stale: true`，前端提示“碎片有改动，建议重跑 stage1”。
这是确定性计算，零 LLM 调用。
"""
import nf_api as api


def handle_materials_list(h):
    """素材列表（materials/raw/*）。"""
    try:
        from utils.materials_manager import MaterialsManager
        mm = MaterialsManager(api.ROOT / "materials" / "raw")
        data = mm.list_materials()
        # P0（2026-12-27）：把作者判定（台账）、上次归并回执、待裁决冲突
        # 与文件行合并成一张表。只读；不写台账、不写素材。
        from utils import material_ledger as ml
        meta = ml.annotate_rows(api.ROOT, data.get("items") or [])
        data["items"] = meta["items"]
        data["ledger"] = meta["ledger"]
        data["receipt"] = meta["receipt"]
        return 200, data
    except Exception as e:                                  # noqa: BLE001
        return 500, {"error": type(e).__name__ + ": " + str(e)[:200]}


def handle_materials_receipt(h):
    """GET /materials/receipt → 上一轮阶段 1 进料回执（只读）。

    `/materials/list` 已经带精简摘要；这里给全量（含 coverage/items），供
    CLI/Agent/界面展开查看。没有回执 = available:false，不冒充"一切正常"。
    """
    try:
        from utils import material_ledger as ml
        r = ml.load_receipt(api.ROOT)
        if not r:
            return 200, {"ok": True, "available": False,
                         "hint": "还没有阶段 1 的进料回执（跑过一次素材归并后才有）"}
        return 200, {"ok": True, "available": True, "receipt": r,
                     "summary": ml.receipt_summary(r)}
    except Exception as e:                                  # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_materials_decision(h, body):
    """POST /materials/decision → 作者批量判定素材（GUI-only）。

    body: `{hashes:[sha256,...], action:"adopt"|"uncertain"|"reject"|"clear",
           reason:"...", names:{sha256: 文件名}}`

    为什么 GUI-only：一条素材要不要用 = 作者的创作决定，与审批同族。外部 Agent
    可以读 `/materials/list` 与 `/materials/receipt`，不能替作者签字。
    """
    from nf_api_domains.project import _gui_only
    guard = _gui_only(h, "素材判定")
    if guard:
        return guard
    body = body if isinstance(body, dict) else {}
    try:
        from utils import material_ledger as ml
        res = ml.decide(api.ROOT, body.get("hashes"), body.get("action"),
                        reason=body.get("reason") or "",
                        names=body.get("names") if isinstance(body.get("names"), dict) else {})
        if not res.get("ok"):
            return 400, res
        return 200, res
    except Exception as e:                                  # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_materials_screen(h):
    """GET /materials/screen → 上一次 AI 初筛报告（只读）。

    没有报告就 `available:false`；文件损坏也 `available:false` 但带 `error`，
    不把损坏冒充"还没扫过"。
    """
    try:
        from utils import material_screen as ms
        p = ms.screen_path(api.ROOT)
        if not p.exists():
            return 200, {"ok": True, "available": False,
                         "hint": "还没做过素材 AI 初筛"}
        data = ms.load_screen(api.ROOT)
        if data is None:
            return 200, {"ok": False, "available": False,
                         "error": "上次初筛报告解析失败（文件在，但读不出）；可重扫一次覆盖"}
        data = dict(data)
        data["available"] = True
        data["ok"] = True
        return 200, data
    except Exception as e:                                  # noqa: BLE001
        return 500, {"ok": False, "available": False,
                     "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_materials_screen_start(h, body):
    """POST /materials/screen → 起一个后台 AI 初筛任务（只产候选）。

    先查模型通道：`engine: self` 没有模型通道，直接 400，不排一个注定失败的
    job。真正产出后，冲突候选进 `manual_conflicts.json` 待裁；噪音候选只进
    `material_screen.json`，等作者在素材页自己判。
    """
    try:
        cfg, proj = api.load_all()
        if not proj:
            return 400, {"ok": False,
                         "error": "工作区还没初始化，先建项目再初筛素材"}
        try:
            api._client_for_env(cfg, "architect")
        except Exception as e:                              # noqa: BLE001
            return 400, {"ok": False,
                         "error": "AI 初筛要调用模型，当前引擎不可用：" +
                                  type(e).__name__ + ": " + str(e)[:240]}

        def _run():
            from utils import material_screen as ms
            from utils.db import RunDB
            db = RunDB(api.ROOT / "logs" / "runs.db")
            try:
                client = api._client_for_env(cfg, "architect")
                ok, msg, _payload = ms.screen_materials(
                    cfg=cfg, proj=proj, client=client, root=str(api.ROOT), db=db)
                return ok, msg
            finally:
                db.close()

        jid, err = api.start_job("material_screen", _run)
        if err:
            return 409, {"ok": False, "error": err}
        return 202, {"ok": True, "job_id": jid,
                     "message": "素材 AI 初筛已开始；只产候选，不改判定"}
    except Exception as e:                                  # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_materials_read(h, name):
    """读取单个素材正文（名字经 unquote 解析，`MaterialsManager` 内部防穿越）。"""
    try:
        from utils.materials_manager import MaterialsManager
        mm = MaterialsManager(api.ROOT / "materials" / "raw")
        content = mm.read_content(name)
        return 200, {"ok": True, "name": name, "content": content}
    except Exception as e:                                  # noqa: BLE001
        return 400, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_materials_reconcile(h):
    """索引与实物对账（GET /materials/reconcile，零 token，只读）。

    为什么放读侧：它只回答“登记表说的和盘上有的差多少”，不修任何东西。
    管线的真源一直是文件系统（stage1 扫盘 + `utils.meta_detect` 排元文件），
    这个端点只是把“元文件会骗人”这件事摆到作者面前。

    返回 `verdict` ∈ consistent | mismatch | no_meta；前端据此显示横幅。
    """
    try:
        from utils.index_reconcile import reconcile
        scraps = api.scraps_dir_path()
        scraps_rel = str(scraps)
        try:
            scraps_rel = str(scraps.relative_to(api.ROOT)).replace("\\", "/")
        except ValueError:
            pass
        return 200, reconcile(api.ROOT, [("raw", "materials/raw"),
                                         ("scraps", scraps_rel)])
    except Exception as e:                                  # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_materials_scan(h):
    """GET /materials/scan → 阶段 1 会读哪几篇、跳过哪几篇（零 token，只读）。

    2026-11-25 作者原话：“用户根本不知道自己的东西是不是结构化卡片。”
    这里不再让界面用“卡片 / 碎片”这种内部词去考用户，而是直接回答两件事：
    阶段 1 读不读、为什么跳过。判据单一事实源 = `utils.meta_detect`。
    """
    try:
        from utils.meta_detect import scan_summary
        out = scan_summary(api.ROOT / "materials" / "raw")
        out["dir"] = "materials/raw"       # 与 /materials/list 同口径：只回相对路径
        out["ok"] = True
        out["hint"] = ("阶段 1 只读这里列出的 .md / .txt / .markdown / .docx，"
                       "不要求模板格式；原始碎片不会直接进归并。")
        # 台账里被作者判否的素材不算“会读”：它们在 stage1 进料前就被硬排除。
        # 不然界面会一边说“会读 N 篇”，一边在列表里标着“否决”。
        try:
            from utils import material_ledger as ml
            rejected = ml.rejected_hashes(api.ROOT)
            if rejected:
                raw = api.ROOT / "materials" / "raw"
                still_read, moved = [], []
                for rel in out.get("read") or []:
                    try:
                        sha = ml.sha256_file(raw / rel)
                    except Exception:                           # noqa: BLE001
                        sha = ""
                    if sha and sha in rejected:
                        moved.append({"name": rel, "reason": "作者已判否（不进阶段 1）"})
                    else:
                        still_read.append(rel)
                out["read"] = still_read
                out["read_count"] = len(still_read)
                out["skipped"] = list(out.get("skipped") or []) + moved
                out["skip_count"] = len(out["skipped"])
                out["hint"] += " 已判否的素材记在“跳过”里，不会进阶段 1。"
        except Exception as e:                              # noqa: BLE001
            out.setdefault("warnings", []).append(
                "台账读取失败（会读/跳过未扣除判否）：" + type(e).__name__ + ": " + str(e)[:120])
        return 200, out
    except Exception as e:                                  # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_scraps_list(h):
    """原始碎片列表：按簇分组 + 时间轴 + 前瞻备忘（确定性，零 LLM）。

    `index_stale` 的语义：`data/setting/scraps_index.json` 记录的内容指纹
    与当前碎片目录不一致 → 说明碎片有改动但还没重跑 stage1。
    """
    try:
        from utils.scrap_cluster import collect as _scollect
        sdir = api.scraps_dir_path()
        index, warnings = _scollect(str(sdir))
        stale = True
        idx = api.ROOT / "data" / "setting" / "scraps_index.json"
        if idx.exists():
            try:
                stale = (api.json.loads(idx.read_text(encoding="utf-8"))
                         .get("content_fingerprint")
                         != index["content_fingerprint"])
            except Exception:                               # noqa: BLE001
                stale = True
        rel = str(sdir.relative_to(api.ROOT)).replace("\\", "/") \
            if str(sdir).startswith(str(api.ROOT)) else str(sdir)
        return 200, {
            "ok": True,
            "dir": rel,
            "count": index["stats"]["scrap_count"],
            "stats": index["stats"],
            "clusters": index["clusters"],
            "timeline": index["timeline"],
            "lookaheads": index["lookaheads"],
            "warnings": warnings + index["warnings"],
            "index_stale": stale,
            "index_path": "data/setting/scraps_index.json",
        }
    except Exception as e:                                  # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_scraps_read(h):
    """读取单个碎片正文（?name=）。"""
    name = (h._query().get("name") or [""])[0]
    try:
        from utils.materials_manager import MaterialsManager
        mm = MaterialsManager(api.scraps_dir_path())
        return 200, {"ok": True, "name": name, "content": mm.read_content(name)}
    except Exception as e:                                  # noqa: BLE001
        return 400, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_setting_current(h):
    """读取设定集 data/setting/setting.json。

    附带 `mtime`（2026-11-13，问题总账第 7 条同族）：界面保存时把它原样带回来，
    盘上变了就拒收。界面持的是**打开那一刻**的副本，中间 CLI / 外部 Agent /
    另一个窗口改过盘时，整份提交会把别人的改动**静默覆盖**（设定集尤其伤）。
    """
    try:
        setting_path = api.ROOT / "data" / "setting" / "setting.json"
        if setting_path.exists():
            return 200, {"ok": True,
                         "mtime": setting_path.stat().st_mtime,
                         "setting": api.json.loads(setting_path.read_text(encoding="utf-8"))}
        return 404, {"error": "setting.json 不存在"}
    except Exception as e:                                  # noqa: BLE001
        return 500, {"error": type(e).__name__ + ": " + str(e)[:200]}


def handle_setting_appearances(h):
    """角色出场统计（只读）：供关系图定节点大小/描边。

    附带 `alias` 表（data/setting/alias.json）—— 前端把别名归并到主名的
    判定不能各写一份，否则同一角色在图上会裂成两个节点。
    """
    try:
        ap = api.ROOT / "data" / "state" / "appearances.json"
        if not ap.exists():
            return 200, {"ok": False,
                         "hint": "先跑 python scripts/appearances.py"
                                 "（或 POST /appearances/refresh）"}
        data = api.json.loads(ap.read_text(encoding="utf-8"))
        alias = {}
        alias_path = api.ROOT / "data" / "setting" / "alias.json"
        if alias_path.exists():
            try:
                alias = api.json.loads(alias_path.read_text(encoding="utf-8"))
            except Exception:                               # noqa: BLE001
                alias = {}
        return 200, {"ok": True, "alias": alias, **data}
    except Exception as e:                                  # noqa: BLE001
        return 500, {"error": type(e).__name__ + ": " + str(e)[:200]}


def handle_materials_move(h, body):
    """POST /materials/move {names:[...], to:"cards"|"scraps"} → 批量移动（可撤回）。

    2026-11-05（试跑第 6 条）：作者把素材误拖进“结构化素材”后无法撤回。
    这里一次给三件：批量、目标明确、可撤回（日志见 utils.materials_ops）。
    """
    import nf_api as api
    try:
        from utils import materials_ops as ops
        names = body.get("names") or []
        if not isinstance(names, list) or not names:
            return 400, {"ok": False, "error": "names 必填（文件名数组）"}
        to = str(body.get("to") or "").strip()
        ok, res = ops.move_many(api.ROOT, names, to)
        if not ok:
            return 400, {"ok": False, **res}
        res["ok"] = True
        return 200, res
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_materials_delete(h, body):
    """POST /materials/delete {name} 或 {names:[...], confirm:true} → 删除（进回收站，可撤回）。

    2026-11-05（试跑第 6 条）：删除改成**可撤回** —— 文件搬进
    `data/state/materials_trash/<ts>/`，`/materials/undo` 能搬回来。
    · 单条（`name`）沿用老形状，界面上的“删除”按钮不用带 confirm；
    · 批量（`names` 且 >1）必须 `confirm: true`（界面二次确认后带）。
    """
    import nf_api as api
    try:
        from utils import materials_ops as ops
        if isinstance(body.get("names"), list) and body["names"]:
            names = body["names"]
        elif body.get("name"):
            names = [body["name"]]
        else:
            return 400, {"ok": False, "error": "name 或 names 必填"}
        if len(names) > 1 and not body.get("confirm"):
            return 400, {"ok": False,
                         "error": "批量删除需要 confirm=true（界面二次确认后带上）"}
        ok, res = ops.delete_many(api.ROOT, names)
        res["ok"] = bool(ok)
        return (200 if ok else 400), res
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_materials_undo_get(h):
    """GET /materials/undo → 可撤回的操作清单（新的在前，最多 20 条）。"""
    import nf_api as api
    try:
        from utils import materials_ops as ops
        return 200, {"ok": True, "entries": ops.journal(api.ROOT)}
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_materials_undo(h, body):
    """POST /materials/undo → 撤回最近一步（移动搬回原目录 / 删除从回收站搬回）。"""
    import nf_api as api
    try:
        from utils import materials_ops as ops
        ok, res = ops.undo_last(api.ROOT)
        res["ok"] = bool(ok)
        return (200 if ok else 400), res
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


# 本模块负责的端点（供自检与文档）
def handle_materials_import_tavern(h, body):
    """导入酒馆角色卡 / 世界书（竞品三路之二，2026-11-07）。

    `{paths:[...]}` 或 `{path:"..."}`；`dry_run` 只报告不落盘。
    **只写 materials/raw**：导入是“把料放进来”，归并仍走阶段 1 与作者审批。
    同名素材卡默认不覆盖（素材是作者的数据）——要覆盖必须显式 `overwrite:true`。
    """
    try:
        body = body or {}
        paths = body.get("paths") or ([body.get("path")] if body.get("path") else [])
        paths = [str(x) for x in paths if str(x or "").strip()]
        if not paths:
            return 400, {"ok": False, "error": "paths 必填（角色卡 .png/.json 或世界书 .json）"}
        from utils import tavern_import as TI
        out = api.ROOT / "materials" / "raw"
        results = [TI.import_file(p, out_dir=out, dry_run=bool(body.get("dry_run")),
                                  overwrite=bool(body.get("overwrite")))
                   for p in paths]
        ok = all(r.get("ok") for r in results)
        return (200 if ok else 400), {"ok": ok, "results": results,
                                      "written": sum(len(r.get("written") or []) for r in results),
                                      "skipped": sum(len(r.get("skipped") or []) for r in results)}
    except Exception as e:                                   # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_pool_stats(h):
    """GET /pool/stats → 旧段落池的规模与建索引时间（零 token 只读）。

    没有索引时返回 `exists=false` 并说清怎么建 —— 空索引与“还没建”不是一回事。
    """
    from utils import paragraph_pool as pp
    try:
        st = pp.stats(api.ROOT)
        out = dict({"ok": True}, **st)
        if not st.get("exists"):
            out["hint"] = "还没建索引 —— 点“重建索引”（只读归档书档，不花钱）"
        return 200, out
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_pool_search(h):
    """GET /pool/search?q=&person=&place=&book=&limit=&offset= → 检索旧段落（零 token）。

    **只在你查的时候才算**：写作提示词一个字都不引用这个池子（作者 2026-11-14 拍板
    “只在我要用时才召回”）。没有条件时返回空 + 提示，不一次性吐全量。
    """
    from utils import paragraph_pool as pp
    try:
        q = h._query()
        res = pp.search(
            api.ROOT,
            q=(q.get("q") or [""])[0],
            person=(q.get("person") or [""])[0],
            place=(q.get("place") or [""])[0],
            book=(q.get("book") or [""])[0],
            limit=(q.get("limit") or [pp.DEFAULT_LIMIT])[0],
            offset=(q.get("offset") or [0])[0],
        )
        return 200, res
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_pool_facets(h):
    """GET /pool/facets → 索引里真出现过的人名 / 地名（给检索下拉，零 token）。"""
    from utils import paragraph_pool as pp
    try:
        return 200, dict({"ok": True}, **pp.facets(api.ROOT))
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_pool_build(h, body):
    """POST /pool/build → 重建旧段落索引（零 token，只读归档书档 + 只写自己的索引）。

    不属于“作者拍板”类：它不改书稿、不改设定、不花钱，谁跑都是同一份结果。
    """
    from utils import paragraph_pool as pp
    try:
        st = pp.build(api.ROOT)
        return 200, {"ok": True, "stats": st, "path": str(pp.index_path(api.ROOT))}
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


ROUTES = (
    ("GET", "/materials/list", handle_materials_list),
    ("POST", "/materials/import_tavern", handle_materials_import_tavern),
    ("POST", "/materials/move", handle_materials_move),
    ("POST", "/materials/delete", handle_materials_delete),
    ("GET", "/materials/undo", handle_materials_undo_get),
    ("POST", "/materials/undo", handle_materials_undo),
    ("GET", "/materials/reconcile", handle_materials_reconcile),
    ("GET", "/materials/scan", handle_materials_scan),
    ("GET", "/materials/receipt", handle_materials_receipt),
    ("GET", "/materials/screen", handle_materials_screen),
    ("POST", "/materials/screen", handle_materials_screen_start),
    ("POST", "/materials/decision", handle_materials_decision),
    ("GET", "/materials/read/{name}", handle_materials_read),
    ("GET", "/scraps/list", handle_scraps_list),
    ("GET", "/scraps/read", handle_scraps_read),
    ("GET", "/setting/current", handle_setting_current),
    ("GET", "/setting/appearances", handle_setting_appearances),
    # 旧段落池（2026-11-14，P1=A）：只在作者查的时候用，不自动进写作上下文。
    ("GET", "/pool/stats", handle_pool_stats),
    ("GET", "/pool/search", handle_pool_search),
    ("GET", "/pool/facets", handle_pool_facets),
    ("POST", "/pool/build", handle_pool_build),
)
