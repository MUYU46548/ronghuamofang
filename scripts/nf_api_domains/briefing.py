# -*- coding: utf-8 -*-
"""写前问询台域模块（2026-12-02）。

## 边界

本模块只做**问询台的数据端点**：读题面、读写规格书、把规格书写成 setting.json。
**不含任何界面形态假设** —— 独立页签 / 新建向导的一步 / 外部 Agent 调用，
三种都能用同一组端点。

## 为什么产物是 setting.json

`stage1_consolidate.run_stage` 在“素材为空 + 已有有效 setting.json”时本来就
直接空转通过，随后 stage2/3/4 全正常。所以**不需要新阶段**，
把规格书写成 setting.json 就能让"没素材的书"从零跑起来。

## 三条拆分纪律（`docs/agents/api-domains.md`）

1. `handle_*(h, ...)` 只 `return (status, payload)`，绝不调 `h._send()`
   —— 当前域的端点都是同步短操作，不涉及 SSE。
2. 取 `nf_api` 的模块级名字一律 `import nf_api as api` + `api.ROOT`
   —— **禁止** `from nf_api import ROOT`（会把 ROOT 拷成死值，`--root` 失效）。
3. 分发器留在 `nf_api.py`，本模块只提供 `ROUTES`。

## Agent 模式口径

- 读题面 / 读规格书 / 预览映射：**只读**，Agent 可调用。
- 写规格书：那是**创作决策**（用户说他要什么故事），与 `chapter.target_words`、
  `writing_rules` 同档 —— Agent 可代设，不进 `FORBIDDEN_IN_AGENT_MODE`。
- **写 setting.json 即等于"定稿设定集"** → 与审批同族。这条不进禁用名单会出问题：
  外部 Agent 一条 POST 就能把用户的设定集整体换掉，而 stage1 的审批门形同虚设。
  因此 `POST /briefing/apply` 要求 **GUI 双因子来源**（同 `/chapters/save`）。
"""
import nf_api as api


def handle_questionnaire(h):
    """`GET /briefing/questionnaire` —— 题面（三层 15 题，每题带验收判据）。"""
    try:
        from utils import briefing as bf
        return 200, {"ok": True, **bf.questionnaire()}
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": "%s: %s" % (type(e).__name__, str(e)[:200])}


def handle_spec_get(h):
    """`GET /briefing/spec` —— 当前规格书（还没答 = exists:false，不是 404）。"""
    try:
        from utils import briefing as bf
        spec = bf.load_spec(api.ROOT)
        if spec is None:
            return 200, {"ok": True, "exists": False, "spec": None,
                         "hint": "还没答过题；POST /briefing/spec 保存第一版"}
        answers = spec.get("answers") or {}
        return 200, {"ok": True, "exists": True, "spec": spec,
                     "answered": len(answers),
                     "total": len(bf.QUESTIONS),
                     "chars": len(bf.spec_to_markdown(spec))}
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": "%s: %s" % (type(e).__name__, str(e)[:200])}


def handle_spec_preview(h):
    """`GET /briefing/preview` —— 规格书正文（.md，人读）+ 映射摘要。

    人读件走 GET 而不是 POST：作者在界面上"看一眼我答出了什么"时不该产生写动作。
    """
    try:
        from utils import briefing as bf
        spec = bf.load_spec(api.ROOT)
        if spec is None:
            return 200, {"ok": True, "exists": False, "markdown": "",
                         "hint": "还没有规格书"}
        setting = bf.spec_to_setting(spec)
        return 200, {
            "ok": True, "exists": True,
            "markdown": bf.spec_to_markdown(spec),
            "stats": {
                "characters": len(setting["characters"]),
                "world": sum(len(v) for v in setting["world"].values()),
                "fragments": len(setting["plot_fragments"]),
                "not_adopted": len(setting["_meta"]["spec"]["not_adopted"]),
            },
        }
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": "%s: %s" % (type(e).__name__, str(e)[:200])}


def handle_spec_save(h, body):
    """`POST /briefing/spec {spec}` —— 保存规格书（备份 + 回读校验）。

    四类校验都在 `briefing.save_spec`（题号 / 选项号 / mode / 自写非空）。
    未答的题**不补默认值** —— 留白是合法状态。
    """
    try:
        from utils import briefing as bf
        spec = (body or {}).get("spec") if isinstance(body, dict) else None
        if not isinstance(spec, dict):
            return 400, {"ok": False, "error": "spec 必须是对象"}
        ok, msg = bf.save_spec(spec, api.ROOT)
        if not ok:
            return 400, {"ok": False, "error": msg}
        return 200, {"ok": True, "message": msg,
                     "answered": len(spec.get("answers") or {}),
                     "total": len(bf.QUESTIONS)}
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": "%s: %s" % (type(e).__name__, str(e)[:200])}


def handle_apply(h, body):
    """`POST /briefing/apply` —— 规格书 → `data/setting/setting.json`。

    **这是"能把没素材的书跑起来"的那一步。** 写完之后：
      - `stage1` 会判"无新素材 + 已有有效设定集" → 直接空转通过；
      - `stage2` 拿到设定摘要、`stage4` 按大纲点名抽角色卡，全都能读到。

    ⚠️ 写 setting.json = **定稿设定集**，与审批同族：要求 GUI 双因子来源。
    外部 Agent 拿到这条等于能整体换掉用户的设定，再让 stage1 的审批门变成摆设。
    """
    # GUI 双因子：唯一实现是 agent_guard.is_trusted_gui（来源头 + 主进程签发 token）。
    # ⚠️ 不能写 `api.is_trusted_gui` —— nf_api 里它是**函数内局部导入**，
    # 模块级没有这个名字（2026-12-02 实测踩到，AttributeError）。
    from utils.agent_guard import is_trusted_gui
    if not is_trusted_gui(getattr(h, "headers", None) or {}):
        try:
            api._log_audit("/briefing/apply", "POST", 403, source="agent",
                           detail="briefing-apply-denied")
        except Exception:                                      # noqa: BLE001
            pass
        return 403, {"ok": False, "error": "写设定集属于定稿动作，只能在桌面端里做",
                     "hint": "外部 Agent 可以读 /briefing/questionnaire 与 /briefing/preview，"
                             "不能替作者定稿"}
    try:
        from utils import briefing as bf
        ok, msg, stats = bf.apply_to_setting(root=api.ROOT)
        if not ok:
            return 400, {"ok": False, "error": msg}
        return 200, {"ok": True, "message": msg, "stats": stats,
                     "hint": "现在可以从阶段 1 开始跑：它会因为“无素材但已有设定集”直接空转通过"}
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": "%s: %s" % (type(e).__name__, str(e)[:200])}


def handle_merge_discuss(h, body):
    """`POST /briefing/merge-discuss` —— 把**已定稿**的书级讨论并进规格书。

    ## 为什么要这一步（2026-12-02）

    讨论能聊、能定稿；问询台能出 `setting.json`。但两条路之间原本没有桥 ——
    聊透了还得再填一遍 15 题问卷，而且聊出来的结论永远流不进设定集。
    本端点补上那一段：定稿结论 → `spec.brain` → （再由 `/briefing/apply`）→ `setting.json`。

    ## 为什么它也要 GUI 双因子

    它**改写规格书**（用户的创作决策）。放给外部 Agent 等于让它替你决定
    "这本书是什么故事"——与 `/briefing/apply` 同一档，不是可读接口。

    ## 参数

    无（body 可空）。合并对象是盘上已定稿的讨论，不接受调用方指定，
    免得"从别处塞一段结论进来"绕过定稿这道人工闸。
    """
    from utils.agent_guard import is_trusted_gui
    if not is_trusted_gui(getattr(h, "headers", None) or {}):
        try:
            api._log_audit("/briefing/merge-discuss", "POST", 403, source="agent",
                           detail="merge-discuss-denied")
        except Exception:                                      # noqa: BLE001
            pass
        return 403, {"ok": False, "error": "合并讨论结论会改写规格书，只能在桌面端里做",
                     "hint": "外部 Agent 可以读 /briefing/preview 看结果，不能替你拍板"}
    try:
        from utils import discuss_to_spec as d2s
        ok, msg, stats = d2s.merge_into_spec(root=str(api.ROOT))
        if not ok:
            return 400, {"ok": False, "error": msg, "stats": stats}
        hint = ("下一步：`POST /briefing/apply` 把它写进设定集，然后就能从阶段 1 开跑"
                if not stats.get("conflicts")
                else "有 %d 处冲突（规格书已填 vs 讨论结论）：已保留规格书原值，"
                     "冲突明细见 stats.conflict_detail，请你决定后再改" % stats["conflicts"])
        return 200, {"ok": True, "message": msg, "stats": stats, "hint": hint}
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": "%s: %s" % (type(e).__name__, str(e)[:200])}


# 本模块负责的端点（供自检与文档）
ROUTES = (
    ("GET", "/briefing/questionnaire", handle_questionnaire),
    ("GET", "/briefing/spec", handle_spec_get),
    ("GET", "/briefing/preview", handle_spec_preview),
    ("POST", "/briefing/spec", handle_spec_save),
    ("POST", "/briefing/apply", handle_apply),
    ("POST", "/briefing/merge-discuss", handle_merge_discuss),
)
