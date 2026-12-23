# -*- coding: utf-8 -*-
"""设定集状态域：素材冲突清单 / canon 快照 / 人工拍板。

## 为什么单列一个域

这三条是 A3（素材库状态机）的**读侧 + 写侧**入口，服务对象是**外部 Agent**
（经 `nf_mcp.py` 暴露成 MCP 工具）。它们只碰 `data/setting/` 下的**既有产物**
（`merge_audit.json` / `canon.json` / `tombstones.json` / `setting.json`），
**不新造数据层** —— 与域模块“薄适配”的本分一致。

## 语义红线

1. **`checked=false` ≠“没有冲突”**：设定集不存在 / 解析失败时 audit 给的是
   `checked=false`。必须原样透出，让调用方看见“**没查**”而不是“一致”
   （A3 的 W7 教训：空结果被读成通过）。
2. **reject 必须写原因**：无原因的否决，三天后自己也看不懂（同沙盒审核域）。
3. **人工拍板 > 机器判定**：`set_entry_status` 打 `status_source="human"` 标记，
   下一轮 stage1 的 `apply_status` 会跳过它 —— 否则拍板被机器判定抹掉 = 白拍。
4. **`body` 由 `do_POST` 传入**：handler 里**绝不**再调 `h._body()`（请求体是
   一次性流，二次读会挂到客户端超时，表现为“点了没反应”且服务端日志空白）。
"""
import nf_api as api


def _bad(msg):
    return 400, {"ok": False, "error": msg}


def _paths():
    """本域路径**全部**从 `api.ROOT` 现取，不用相对路径。

    属性访问（而非 `from nf_api import ROOT`）是硬要求：`--root` 与测试的临时
    项目根会**重设** `nf_api.ROOT`，`from ... import` 会把值拷死。
    另外这些路径**绝不能**写成 CWD 相对 —— nf_api 不再 chdir，相对路径在
    `--root` 下会读写到启动目录而不是项目根。
    """
    base = api.ROOT / "data" / "setting"
    return {
        "setting": base / "setting.json",
        "canon": base / "canon.json",
        "tombstones": base / "tombstones.json",
        "audit": base / "merge_audit.json",
        "materials": api.ROOT / "materials" / "raw",
    }


def _slim_conflict(c, limit=200):
    """冲突条目瘦身：MCP 的返回值会整段进模型上下文，超长字段要截断。"""
    vals = []
    for v in (c.get("values") or []):
        if isinstance(v, dict):
            vals.append({"value": str(v.get("value") or "")[:limit],
                         "file": v.get("file") or v.get("source") or ""})
        else:
            vals.append({"value": str(v)[:limit], "file": ""})
    return {"name": c.get("name"), "field": c.get("field"),
            "severity": c.get("severity"), "values": vals}


def _count_entries(data):
    """各顶层键的条目数（world 取子类目合计）。"""
    out = {}
    for k, v in (data or {}).items():
        if k == "_meta":
            continue
        if isinstance(v, list):
            out[k] = len(v)
        elif isinstance(v, dict):
            out[k] = sum(len(x) if isinstance(x, list) else 1 for x in v.values())
    return out


def handle_setting_conflicts(h):
    """GET /setting/conflicts → 素材冲突清单 + 状态分布 + 墓碑（零 token）。

    调用方（外部 Agent）应重点看两条：
      · `review_conflicts` —— **机器裁不了、必须人拍板**的分歧（带双方出处）；
      · `checked` —— false 表示**根本没查**（设定集缺失/损坏），此时
        `review_conflicts` 为空**不代表没有冲突**。
    """
    from utils import material_state as ms
    from utils import manual_conflicts as mc
    p = _paths()
    try:
        report = ms.audit(str(p["setting"]), str(p["materials"]), str(p["tombstones"]))
    except Exception as e:                                    # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}
    rev = report.get("review_conflicts") or []
    # 演变（第 8 条）：跨时期的不同取值。**不是冲突**，但读的人要能分清
    # “设定本来就在变”和“有人漏标时期”（后者 suspect=True）。
    evo = report.get("evolutions") or []
    evo_slim = []
    for e in evo[:50]:
        evo_slim.append({
            "name": e.get("name"), "field": e.get("field"),
            "suspect": bool(e.get("suspect")), "note": e.get("note") or "",
            "values": [{"period": v.get("period") or "",
                        "value": str(v.get("value") or "")[:200]}
                       for v in (e.get("values") or [])],
        })
    manual = mc.as_conflicts(api.ROOT)
    manual_pending = [c for c in manual if not c.get("decided")]
    return 200, {
        "ok": True,
        "checked": bool(report.get("checked")),
        "reason": report.get("reason") or "",
        # 自动检出（素材卡之间）+ 人工摆出（自由文本素材之间）合并成一张清单：
        # 作者只该看到“要裁的事”，不该关心它是哪条路找出来的。
        "review_conflicts": [_slim_conflict(c) for c in rev] + manual,
        "review_count": len(rev) + len(manual_pending),
        "manual_stats": mc.stats(api.ROOT),
        "evolutions": evo_slim,
        "evolution_count": len(evo),
        "evolution_suspect": sum(1 for e in evo if e.get("suspect")),
        "counts": report.get("counts"),
        "tombstones": report.get("tombstones"),
        "card_count": report.get("card_count"),
        # 0 张卡的时候最容易被读成“没有冲突”（实测工作区 46 份素材一份都没被认出来，
        # 界面照样显示“没有待裁决分歧”）。这里把“没扫到”与“确实没有”分开说。
        "hint": ("一份素材卡都没认出来（0 张）—— 卡片要写成“# 角色：名字”这样的标题，"
                 "字段写在“## 基本信息”下面的“- 字段：值”。"
                 + ("下面 %d 条是人工整理的分歧，照样要你裁；" % len(manual_pending)
                    if manual_pending else "这次连人工整理的分歧也没有；")
                 + "“没有待裁决”不等于素材之间没矛盾，它只说明这两条路都没找到。"
                 if not report.get("card_count") else ""),
        "audited_at": report.get("audited_at"),
        "audit_path": str(p["audit"]),
    }


def handle_setting_canon(h):
    """GET /setting/canon[?full=1] → canon 快照元信息（默认**不含全文**）。

    为什么默认不给全文：canon 是全量设定集，几万字符，直接塞进 Agent 上下文
    既贵又容易淹没重点。需要全文时显式 `?full=1`。
    """
    q = h._query()
    full = str((q.get("full") or ["0"])[0]).lower() in ("1", "true", "yes")
    p = _paths()
    cp = p["canon"]
    if not cp.exists():
        return 200, {
            "ok": True, "exists": False, "path": str(cp),
            "hint": "尚未冻结：stage1 完成后 `python scripts/approve.py --stage 1` "
                    "会自动冻结 canon 快照",
        }
    try:
        data = api.json.loads(cp.read_text(encoding="utf-8"))
    except Exception as e:                                    # noqa: BLE001
        return 500, {"ok": False, "error": "canon 解析失败: " + repr(e)}
    meta = data.get("_meta") or {}
    out = {
        "ok": True, "exists": True, "path": str(cp),
        "frozen_at": meta.get("canon_frozen_at"),
        "counts": _count_entries(data),
    }
    if full:
        out["content"] = data
    else:
        out["hint"] = "全文可能很大，需要时加 ?full=1"
    return 200, out


def handle_setting_status(h, body):
    """POST /setting/status {name, action: adopt|reject|uncertain, reason?} → 人工拍板。

    行为：
      · `reject` → **先写墓碑**（墓碑按名字生效，不依赖设定集条目），再把条目
        标为 rejected。无条目也成功（“不得复活”立即生效）。
      · `adopt` / `uncertain` → 改设定集条目的 status；**条目不存在则 404**
        （这两种状态只能挂在条目上，凭空记没有意义）。
      · 拍板后刷新一次审计（`merge_audit.json`），让冲突清单反映最新状态；
        这一步失败**不影响**拍板本身。
    """
    from utils import material_state as ms
    p = _paths()
    body = body if isinstance(body, dict) else {}
    name = str(body.get("name") or "").strip()
    action = str(body.get("action") or "").strip().lower()
    reason = str(body.get("reason") or "").strip()
    if not name:
        return _bad("name 必填（要拍板的条目名）")
    mapping = {"adopt": ms.STATUS_ADOPTED,
               "reject": ms.STATUS_REJECTED,
               "uncertain": ms.STATUS_UNCERTAIN}
    if action not in mapping:
        return _bad("action 必须是 adopt / reject / uncertain 之一，收到: "
                    + (action or "(空)"))
    if action == "reject" and not reason:
        return _bad("reject 必须填 reason（说明为什么否决）——"
                    "无原因的否决，三天后自己也看不懂")
    status = mapping[action]
    try:
        if action == "reject":
            ms.add_tombstone(name, reason, source="mcp", path=str(p["tombstones"]))
        hit, msg = ms.set_entry_status(name, status, reason,
                                       setting_path=str(p["setting"]))
        if not hit and action != "reject":
            return 404, {
                "ok": False, "error": msg,
                "hint": "设定集里没有该条目（可能尚未归并）。若只想阻止它复活，"
                        "用 action=reject（写墓碑，不依赖条目）。",
            }
        try:
            report = ms.audit(str(p["setting"]), str(p["materials"]),
                              str(p["tombstones"]))
            if report.get("checked"):
                ms.write_audit(report, str(p["audit"]))
        except Exception:                                     # noqa: BLE001
            pass
        tombs = sorted((ms.load_tombstones(str(p["tombstones"])).get("entries") or {}).keys())
        return 200, {"ok": True, "message": msg, "name": name, "status": status,
                     "entry_hit": hit, "tombstones": tombs}
    except Exception as e:                                    # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_setting_provenance(h):
    """GET /setting/provenance?name=X&kind=characters → 条目来源链路（F21）。

    回答三件事：最早哪一版进来、现在这个值从哪版起、来自哪个导入文件。
    没有历史版本时 `traceable=false` 并说明为什么 —— 不编造“第 1 版就有”。
    """
    q = h._query()
    name = str((q.get("name") or [""])[0]).strip()
    kind = str((q.get("kind") or ["characters"])[0]).strip() or "characters"
    if not name:
        return _bad("name 必填（要追溯的条目名）")
    try:
        from utils import setting_provenance as sp
        res = sp.trace(name, root=str(api.ROOT), kind=kind)
    except Exception as e:                                    # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}
    return (200 if res.get("ok") else 400), res


def handle_conflict_resolve(h, body):
    """POST /setting/conflict/resolve → 作者对一条人工分歧拍板（GUI-only）。

    body: `{id, chosen, reason}`；`chosen` 是这条分歧里的某个值，或 `__keep__`（保持现状）、
    `__reject__`（这些说法都不采用）。

    为什么这是 GUI-only：**裁决 = 作者的创作决定**，与审批同族。外部 Agent 可以整理分歧、
    可以读账本，但不能替作者签字 —— 否则“冲突清单”就成了 Agent 自问自答。
    另外这条**只记账不改设定集**：字段映射容易错，宁可留一步人工。
    """
    from nf_api_domains.project import _gui_only
    guard = _gui_only(h, "素材裁决")
    if guard:
        return guard
    from utils import manual_conflicts as mc
    body = body if isinstance(body, dict) else {}
    try:
        ok, payload = mc.resolve(api.ROOT, body.get("id"), body.get("chosen"),
                                 body.get("reason"))
        return (200 if ok else 400), payload
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_decision_ledger(h):
    """GET /setting/decision_ledger → 裁决账本（只追加的流水，只读）。

    给两层用：界面回显“这条裁过没有、选的哪一版、为什么”，
    以及外部 Agent 了解作者已经定过什么（它不该再问一遍）。
    """
    from utils import manual_conflicts as mc
    try:
        led = mc.load_ledger(api.ROOT)
        return 200, {"ok": True, "entries": led.get("entries") or [],
                     "latest": mc.ledger_latest(api.ROOT),
                     "stats": mc.stats(api.ROOT),
                     "path": str(mc.ledger_path(api.ROOT))}
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_setting_names(h):
    """GET /setting/names → 当前设定集里的条目名（供界面下拉/补全，零 token）。"""
    p = _paths()
    sp = p["setting"]
    if not sp.exists():
        return 200, {"ok": True, "exists": False, "characters": [], "world": [],
                     "hint": "还没有 setting.json（阶段 1 尚未完成）"}
    try:
        data = api.json.loads(sp.read_text(encoding="utf-8"))
    except Exception as e:                                    # noqa: BLE001
        return 500, {"ok": False, "error": "setting.json 解析失败: " + repr(e)}

    def names(key):
        out = []
        for e in (data.get(key) or []):
            if not isinstance(e, dict):
                continue
            n = str(e.get("name") or e.get("title") or e.get("名称") or "").strip()
            if n:
                out.append(n)
        return out

    return 200, {"ok": True, "exists": True,
                 "characters": names("characters"), "world": names("world")}


def handle_setting_interaction(h):
    """GET /setting/interaction?a=&b= → 两人同场的互动约束（C 组，零 token）。

    只读设定集里已有的关系原文；关系词命中不了就明说“未知”，
    称呼没写就明说没写 —— 给的是**按关系基调的写作建议**，不是正典。
    """
    q = h._query()
    a = str((q.get("a") or [""])[0]).strip()
    b = str((q.get("b") or [""])[0]).strip()
    if not a or not b:
        return _bad("a / b 必填（两个角色名）")
    try:
        from utils import interaction
        res = interaction.build(str(api.ROOT), a, b)
    except Exception as e:                                    # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}
    return (200 if res.get("ok") else 400), res


# ---------------------------------------------------------------------------
# 设定引用过期（M10，2026-11-04）：条目记 sources（章号 + 版本），改章即待核
# ---------------------------------------------------------------------------

def handle_setting_stale(h):
    """GET /setting/stale → 待核清单（零 token，**读时现算**，不写任何文件）。

    `checked=false` 表示设定集缺失/损坏 = **根本没查**，此时 `items` 为空
    不代表没有问题 —— 与冲突清单同一条语义红线。
    """
    try:
        from utils import setting_stale as ss
        return 200, ss.status(str(api.ROOT))
    except Exception as e:                                    # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_setting_impact(h):
    """GET /setting/impact → 设定改过之后，哪些已检查的章要复检（P1-5，零 token）。

    与 `/setting/stale` **方向相反**：那边是“章变了，条目待核”，这边是
    “条目变了，章待复检”。`checked=false` = 还没有基线（阶段 5 没跑过 / 基线坏了），
    意思是**没算过**，不是“全都对得上”。
    """
    try:
        from utils import setting_impact as si
        return 200, si.status(str(api.ROOT))
    except Exception as e:                                    # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_setting_stale_link(h, body):
    """POST /setting/stale/link {dry_run?} → 扫描章节，把现有引用补登记进条目。

    **只增不改**：已登记的那一条哪怕章改过也不刷新版本 —— 否则“点一下扫描”
    就把待核全洗白，机制等于摆设。机械动作，Agent 可调（不是作者的判断）。
    """
    body = body if isinstance(body, dict) else {}
    try:
        from utils import setting_stale as ss
        rep = ss.link(str(api.ROOT), dry_run=bool(body.get("dry_run")))
    except Exception as e:                                    # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}
    return (200 if rep.get("ok") else 400), rep


def handle_setting_stale_review(h, body):
    """POST /setting/stale/review {name, kind?, chapters?[], action: confirm|drop}
    → 作者逐条核对后的恢复（确认还成立 / 移除这条来源）。

    **GUI-only（双因子）**：这是作者的判断 —— 外部 Agent 一条 POST 就能把
    “引用可能已不成立”洗成“已核对”，与代签审批同族。读侧 GET /setting/stale
    不拦（Agent 该看得见待核清单）。
    """
    from nf_api_domains.project import _gui_only
    guard = _gui_only(h, "核对设定引用")
    if guard:
        return guard
    body = body if isinstance(body, dict) else {}
    try:
        from utils import setting_stale as ss
        return ss.review(str(api.ROOT), name=body.get("name"),
                         kind=body.get("kind"), chapters=body.get("chapters"),
                         action=body.get("action") or "confirm")
    except Exception as e:                                    # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_setting_save(h, body):
    """`POST /setting/save {setting, expected_mtime?}` —— 整份写回设定集。

    ## 为什么带指纹（2026-11-13，问题总账第 7 条）
    界面提交的是**它打开那一刻**的副本。中间 CLI / 外部 Agent / 另一个窗口改过盘时，
    无条件覆盖会把别人的改动**静默抹掉**（用户看到的是"我什么都没删，条目没了"）。
    带 `expected_mtime` 且对不上 → 409、一个字都不写；不传 = 老行为（脚本 / 用例 /
    旧客户端照旧，不被拦）。

    ## 顺序不许改
    校验 → 指纹 → 备份 → 写。指纹对不上时连备份都不该产生，否则 `history/` 里会
    堆出一串"没发生过的保存"。

    `body` 由 `do_POST` 传入，这里绝不再调 `h._body()`（一次性流，二次读会挂到超时）。
    """
    import time

    data = body.get("setting") if isinstance(body, dict) else None
    if not data or not isinstance(data, dict):
        return _bad("setting 必须为对象")
    try:
        setting_path = api.ROOT / "data" / "setting" / "setting.json"
        expected = body.get("expected_mtime") if isinstance(body, dict) else None
        if expected is not None:
            disk_mtime = setting_path.stat().st_mtime if setting_path.exists() else None
            try:
                same = (disk_mtime is not None
                        and abs(float(disk_mtime) - float(expected)) <= 0.001)
            except (TypeError, ValueError):
                return _bad("expected_mtime 必须是数字")
            if not same:
                return 409, {
                    "ok": False,
                    "error": "盘上设定集已被改过（外部 Agent / 另一个窗口 / CLI），本次未写入",
                    "mtime": disk_mtime,
                    "hint": "点“刷新”看盘上版本，再决定要不要保存",
                }
        if setting_path.exists():
            backup_dir = api.ROOT / "data" / "setting" / "history"
            backup_dir.mkdir(parents=True, exist_ok=True)
            stamp = time.strftime("%Y%m%d_%H%M%S")
            backup = backup_dir / ("setting_%s.json" % stamp)
            backup.write_text(setting_path.read_text(encoding="utf-8"), encoding="utf-8")
        api.nf_write_text(str(setting_path),
                          api.json.dumps(data, ensure_ascii=False, indent=2))
        return 200, {"ok": True, "mtime": setting_path.stat().st_mtime}
    except Exception as e:                                   # noqa: BLE001
        return 500, {"error": "%s: %s" % (type(e).__name__, str(e)[:200])}


def _relation_overrides_paths():
    """关系覆盖层（2026-12-20，问卷 T2=A）的盘上路径。

    setting.json 一个字不动；用户在图上的类型/强度/隐藏只落这里。
    """
    base = api.ROOT / "data" / "setting"
    return base / "relationOverrides.json", base / "history"


def _empty_relation_overrides():
    return {"version": 1, "kind": "relation-overrides",
            "links": [], "extra_links": [], "nodes": []}


def _normalize_relation_overrides(raw):
    """严格校验并归一覆盖层：坏输入返回 (None, 说明)，不静默丢条目。

    2026-12-21（P3）扩：`extra_links`（平行边，带 id）、`nodes`（阵营）、
    `from_ch/to_ch`（章节区间）、`dir`（方向）。旧文件只有 `links` 照读。
    """
    if not isinstance(raw, dict):
        return None, "overrides 必须是对象"
    if raw.get("version") not in (None, 1):
        return None, "overrides.version 只支持 1"
    if raw.get("kind") not in (None, "relation-overrides"):
        return None, "overrides.kind 只能是 relation-overrides"
    links = raw.get("links")
    if not isinstance(links, list):
        return None, "overrides.links 必须是数组"
    for extra_key in ("extra_links", "nodes"):
        if raw.get(extra_key) is not None and not isinstance(raw.get(extra_key), list):
            return None, "overrides.%s 必须是数组" % extra_key

    # 有向类型（与 console/src/relationTypes.js 的 D-570 表一致；mentor 是原型别名）。
    directed_types = {"created", "master", "custom", "mentor"}

    def _one_link(item, i, field, need_id):
        if not isinstance(item, dict):
            return None, "%s[%d] 必须是对象" % (field, i)
        source = str(item.get("source") or "").strip()
        target = str(item.get("target") or "").strip()
        if not source or not target:
            return None, "%s[%d] 缺 source / target" % (field, i)
        if source == target:
            return None, "%s[%d] source 与 target 不能是同一个角色" % (field, i)
        rel_type = str(item.get("type") or "").strip()
        if not rel_type or len(rel_type) > 40:
            return None, "%s[%d] type 必填且不超过 40 字" % (field, i)
        dir_raw = item.get("dir")
        dir_val = None
        if dir_raw not in (None, ""):
            if dir_raw not in ("one", "none"):
                return None, "%s[%d] dir 只能是 one / none" % (field, i)
            dir_val = dir_raw
        directed = (dir_val == "one") if dir_val else (rel_type in directed_types)
        if not directed and source > target:      # 对称统一朝向；有向保留方向
            source, target = target, source
        entry = {}
        if need_id:
            rid = str(item.get("id") or "").strip()
            if not rid or len(rid) > 64:
                return None, "%s[%d] id 必填且不超过 64 字" % (field, i)
            entry["id"] = rid
        label = item.get("label")
        label = str(label).strip()[:80] if label not in (None, "") else ""
        entry.update({"source": source, "target": target, "type": rel_type, "label": label})
        strength = item.get("strength")
        if strength not in (None, ""):
            try:
                num = float(strength)
            except (TypeError, ValueError):
                return None, "%s[%d] strength 必须是数字" % (field, i)
            if num != num or num < -100 or num > 100:
                return None, "%s[%d] strength 必须在 -100 到 100 之间" % (field, i)
            entry["strength"] = max(-100, min(100, int(round(num))))
        from_raw = item.get("from_ch", item.get("from"))
        if from_raw not in (None, ""):
            try:
                f = int(round(float(from_raw)))
            except (TypeError, ValueError):
                return None, "%s[%d] from_ch 必须是 ≥1 的整数" % (field, i)
            if f < 1:
                return None, "%s[%d] from_ch 必须 ≥ 1" % (field, i)
            entry["from_ch"] = f
        to_raw = item.get("to_ch", item.get("to"))
        if to_raw not in (None, ""):
            try:
                t = int(round(float(to_raw)))
            except (TypeError, ValueError):
                return None, "%s[%d] to_ch 必须是 ≥1 的整数" % (field, i)
            if t < 1:
                return None, "%s[%d] to_ch 必须 ≥ 1" % (field, i)
            if t < entry.get("from_ch", 1):
                return None, "%s[%d] to_ch 不能小于起始章" % (field, i)
            entry["to_ch"] = t
        if dir_val:
            entry["dir"] = dir_val
        if item.get("hidden") is True:
            entry["hidden"] = True
        return entry, ""

    out = []
    seen = set()
    for i, item in enumerate(links):
        entry, why = _one_link(item, i, "links", False)
        if entry is None:
            return None, why
        key = entry["source"] + "\u0000" + entry["target"]
        if key in seen:
            return None, "links[%d] 与前面的条目重复（%s ↔ %s）" % (
                i, entry["source"], entry["target"])
        seen.add(key)
        out.append(entry)

    extra_out = []
    seen_ids = set()
    for i, item in enumerate(raw.get("extra_links") or []):
        entry, why = _one_link(item, i, "extra_links", True)
        if entry is None:
            return None, why
        if entry["id"] in seen_ids:
            return None, "extra_links[%d] id 重复（%s）" % (i, entry["id"])
        seen_ids.add(entry["id"])
        extra_out.append(entry)

    nodes_out = []
    seen_names = set()
    for i, item in enumerate(raw.get("nodes") or []):
        if not isinstance(item, dict):
            return None, "nodes[%d] 必须是对象" % i
        name = str(item.get("name") or "").strip()
        group = str(item.get("group") or "").strip()
        if not name or len(name) > 80:
            return None, "nodes[%d] name 必填且不超过 80 字" % i
        if not group or len(group) > 40:
            return None, "nodes[%d] group 必填且不超过 40 字" % i
        if name in seen_names:
            return None, "nodes[%d] 名字重复（%s）" % (i, name)
        seen_names.add(name)
        nodes_out.append({"name": name, "group": group})

    return {"version": 1, "kind": "relation-overrides",
            "links": out, "extra_links": extra_out, "nodes": nodes_out}, ""


def handle_relation_overrides_get(h):
    """GET /setting/relation_overrides → 覆盖层 + 盘上 mtime；没有文件 = 空覆盖（不是 404）。"""
    path, _hist = _relation_overrides_paths()
    if not path.exists():
        return 200, {"ok": True, "mtime": None, "overrides": _empty_relation_overrides()}
    try:
        raw = api.json.loads(path.read_text(encoding="utf-8"))
        data, why = _normalize_relation_overrides(raw)
        if data is None:
            return 500, {"ok": False, "error": "relationOverrides.json 内容不合法：" + why}
        return 200, {"ok": True, "mtime": path.stat().st_mtime, "overrides": data}
    except Exception as e:                                   # noqa: BLE001
        return 500, {"ok": False, "error": "relationOverrides.json 解析失败：%s: %s"
                     % (type(e).__name__, str(e)[:200])}


def handle_relation_overrides_post(h, body):
    """POST /setting/relation_overrides {overrides, expected_mtime?}。

    与 /setting/save 同一套盘上指纹口径：带 expected_mtime 且对不上 → 409、不写；
    成功写前把旧文件备份到 data/setting/history/relationOverrides_<时间>.json。
    """
    import time

    if not isinstance(body, dict):
        return 400, {"ok": False, "error": "请求体必须是对象"}
    data, why = _normalize_relation_overrides(body.get("overrides"))
    if data is None:
        return 400, {"ok": False, "error": why}
    path, hist = _relation_overrides_paths()
    expected = body.get("expected_mtime")
    if expected is not None:
        try:
            expected_f = float(expected)
        except (TypeError, ValueError):
            return 400, {"ok": False, "error": "expected_mtime 必须是数字"}
        disk_mtime = path.stat().st_mtime if path.exists() else None
        if disk_mtime is None or abs(float(disk_mtime) - expected_f) > 0.001:
            return 409, {
                "ok": False,
                "error": "盘上关系覆盖层已被改过（外部 Agent / 另一个窗口 / CLI），本次未写入",
                "mtime": disk_mtime,
                "hint": "点“重新读取”拿到盘上版本，再决定要不要保存",
            }
    try:
        if path.exists():
            hist.mkdir(parents=True, exist_ok=True)
            stamp = time.strftime("%Y%m%d_%H%M%S")
            backup = hist / ("relationOverrides_%s.json" % stamp)
            backup.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
        path.parent.mkdir(parents=True, exist_ok=True)
        api.nf_write_text(str(path),
                          api.json.dumps(data, ensure_ascii=False, indent=2))
        return 200, {"ok": True, "mtime": path.stat().st_mtime}
    except Exception as e:                                   # noqa: BLE001
        return 500, {"ok": False, "error": "%s: %s" % (type(e).__name__, str(e)[:200])}


# ---------- 关系图节点位置（2026-12-23）：按书名存进项目数据 ----------
#
# 此前只存在浏览器 localStorage（按书名），换机器/清缓存就回到自动布局。
# 独立文件 data/setting/graphPositions.json（不动 setting.json / relationOverrides.json）：
#   {"version": 1, "kind": "graph-positions", "books": {"书名": {"节点key": [x, y]}}}
# 只读/写布局偏好，不进撤销栈；GET 全量给前端按书名取，POST 只更新一本书。

def _graph_positions_paths():
    base = api.ROOT / "data" / "setting"
    return base / "graphPositions.json", base / "history"


def _empty_graph_positions():
    return {"version": 1, "kind": "graph-positions", "books": {}}


def _normalize_positions_map(raw):
    """校验一本书的节点位置：键是节点 key，值是有限数字的 [x, y]。"""
    if raw is None:
        return {}, ""
    if not isinstance(raw, dict):
        return None, "positions 必须是对象"
    if len(raw) > 2000:
        return None, "positions 节点数过多（最多 2000）"
    out = {}
    for k, v in raw.items():
        key = str(k or "").strip()
        if not key or len(key) > 160:
            return None, "positions 的节点 key 必填且不超过 160 字"
        if not isinstance(v, (list, tuple)) or len(v) != 2:
            return None, "positions[%s] 必须是 [x, y]" % key
        try:
            x = float(v[0])
            y = float(v[1])
        except (TypeError, ValueError):
            return None, "positions[%s] 的 x/y 必须是数字" % key
        if not (x == x and y == y and abs(x) != float("inf") and abs(y) != float("inf")):
            return None, "positions[%s] 的 x/y 必须是有限数字" % key
        if abs(x) > 1e6 or abs(y) > 1e6:
            return None, "positions[%s] 的 x/y 超出范围" % key
        out[key] = [round(x, 1), round(y, 1)]
    return out, ""


def _normalize_graph_positions(raw):
    if not isinstance(raw, dict):
        return None, "graphPositions 必须是对象"
    if raw.get("version") not in (None, 1):
        return None, "graphPositions.version 只支持 1"
    if raw.get("kind") not in (None, "graph-positions"):
        return None, "graphPositions.kind 只能是 graph-positions"
    books_raw = raw.get("books")
    if books_raw is None:
        books_raw = {}
    if not isinstance(books_raw, dict):
        return None, "graphPositions.books 必须是对象"
    books = {}
    for bk, pos in books_raw.items():
        name = str(bk or "").strip()
        if not name or len(name) > 200:
            return None, "graphPositions.books 的书名必填且不超过 200 字"
        norm, why = _normalize_positions_map(pos)
        if norm is None:
            return None, "书“%s”：%s" % (name, why)
        books[name] = norm
    return {"version": 1, "kind": "graph-positions", "books": books}, ""


def handle_graph_positions_get(h):
    """GET /setting/graph_positions → 所有书的节点位置；没有文件 = 空表。"""
    path, _hist = _graph_positions_paths()
    if not path.exists():
        return 200, {"ok": True, "books": {}}
    try:
        raw = api.json.loads(path.read_text(encoding="utf-8"))
        data, why = _normalize_graph_positions(raw)
        if data is None:
            return 500, {"ok": False, "error": "graphPositions.json 内容不合法：" + why}
        return 200, {"ok": True, "books": data["books"]}
    except Exception as e:                                   # noqa: BLE001
        return 500, {"ok": False, "error": "graphPositions.json 解析失败：%s: %s"
                     % (type(e).__name__, str(e)[:200])}


def handle_graph_positions_post(h, body):
    """POST /setting/graph_positions {book, positions} → 只更新这一本书的位置（写前备份）。"""
    import time

    if not isinstance(body, dict):
        return 400, {"ok": False, "error": "请求体必须是对象"}
    book = str(body.get("book") or "").strip()
    if not book or len(book) > 200:
        return 400, {"ok": False, "error": "book 必填且不超过 200 字"}
    norm, why = _normalize_positions_map(body.get("positions"))
    if norm is None:
        return 400, {"ok": False, "error": why}
    path, hist = _graph_positions_paths()
    data = _empty_graph_positions()
    if path.exists():
        try:
            cur, bad = _normalize_graph_positions(api.json.loads(path.read_text(encoding="utf-8")))
        except Exception as e:                               # noqa: BLE001
            return 500, {"ok": False, "error": "graphPositions.json 解析失败，未覆盖：%s" % str(e)[:160]}
        if cur is None:
            return 500, {"ok": False, "error": "graphPositions.json 内容不合法，未覆盖：" + bad}
        data = cur
    data["books"][book] = norm
    try:
        if path.exists():
            hist.mkdir(parents=True, exist_ok=True)
            stamp = time.strftime("%Y%m%d_%H%M%S")
            backup = hist / ("graphPositions_%s.json" % stamp)
            if backup.exists():
                backup = hist / ("graphPositions_%s_%d.json" % (stamp, int(time.time() * 1000) % 100000))
            backup.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
        path.parent.mkdir(parents=True, exist_ok=True)
        api.nf_write_text(str(path), api.json.dumps(data, ensure_ascii=False, indent=2))
        return 200, {"ok": True, "book": book, "count": len(norm)}
    except Exception as e:                                   # noqa: BLE001
        return 500, {"ok": False, "error": "%s: %s" % (type(e).__name__, str(e)[:200])}


# ---------- 图上改人物（2026-12-21，P3）：写回 setting.json + 同步引用 ----------
#
# 为什么单列这一段而不是让前端把整份 setting 再 POST /setting/save：
# 关系图只改“一个角色”或“一条引用”，整份 save 会把角色页签里尚未保存的改动
# 一起带上来/冲掉；这里只按名字定位 → 校验指纹 → 备份 → 写盘，改动面可数。
#
# 自决口径（见方寸卡“人物关系编辑器 P3”）：
# - add / ensure / rename / delete 四种 op；ensure 用于批量导入 / 原型 JSON 导入。
# - 改名同步改写：setting 里其他角色 relations 的“对端名”（字符串或对象）、
#   alias.json 里指向旧名的值、relationOverrides.json 的 source/target/nodes.name。
# - 删人同时从其他人 relations 与覆盖层里清掉引用；locked 角色拒绝在图删除。
# - 每次写入前备份到 data/setting/history/；setting 带 expected_mtime 指纹，
#   改名/删人另带 expected_overrides_mtime（给了就查，409 不写）。
# - 出场统计（data/state/appearances.json）是派生数据，不在这里改；界面提示刷新。

_REL_OTHER_KEYS = ("to", "target", "name", "who", "with", "对象", "name_en")


def _char_paths():
    base = api.ROOT / "data" / "setting"
    return {
        "setting": base / "setting.json",
        "overrides": base / "relationOverrides.json",
        "alias": base / "alias.json",
        "history": base / "history",
    }


def _read_json(path):
    return api.json.loads(path.read_text(encoding="utf-8"))


def _write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    api.nf_write_text(str(path), api.json.dumps(data, ensure_ascii=False, indent=2))


def _backup_file(path, hist, prefix):
    import time

    if not path.exists():
        return
    hist.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    frac = "%06d" % int((time.time() % 1) * 1000000)
    backup = hist / ("%s_%s_%s.json" % (prefix, stamp, frac))
    backup.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")


def _clean_char_name(v):
    s = str(v or "").strip()
    return s if s and len(s) <= 80 else None


def _is_locked(entry):
    v = entry.get("locked")
    if isinstance(v, bool):
        return v
    if isinstance(v, str):
        return v.strip().lower() in ("1", "true", "yes", "是")
    return bool(v)


def _find_char(chars, name):
    for i, c in enumerate(chars):
        if isinstance(c, dict) and str(c.get("name") or "").strip() == name:
            return i, c
    return -1, None


def _alias_is_flat_map(alias_raw):
    return isinstance(alias_raw, dict)


def _alias_has_key(alias_raw, name):
    return (isinstance(alias_raw, dict)
            and isinstance(alias_raw.get(name), str)
            and bool(str(alias_raw.get(name)).strip()))


def _rel_candidates(left):
    import re

    out = []

    def _push(x):
        v = str(x or "").strip()
        if v and v not in out:
            out.append(v)

    _push(left)
    _push(re.sub(r"[（(].*?[)）]", "", left))
    for m in re.finditer(r"[（(](.*?)[)）]", left):
        _push(m.group(1))
    for base in list(out):
        if "/" in base or "、" in base:
            for p in re.split(r"[/、]", base):
                _push(p)
    return out


def _rewrite_text_ref(text, old, new):
    """把一条字符串关系的“对端名”从 old 改成 new（冒号右侧描述一字不动）。"""
    import re

    if not isinstance(text, str):
        return text, False
    m = re.search(r"[:：]", text)
    left = text[:m.start()] if m else text
    rest = text[m.start():] if m else ""
    if old not in _rel_candidates(left):
        return text, False
    new_left = re.sub(
        r"(^|[/、（(])" + re.escape(old) + r"(?=[/、)）（(]|$)",
        lambda mm: mm.group(1) + new, left)
    if new_left == left:
        new_left = left.replace(old, new, 1)
    return new_left + rest, True


def _rewrite_dict_ref(item, old, new):
    changed = False
    for k in _REL_OTHER_KEYS:
        v = item.get(k)
        if isinstance(v, str) and v.strip() == old:
            item[k] = new
            changed = True
    return changed


def _remove_text_ref(text, old):
    """删人时从一条字符串关系里去掉指向 old 的部分；整条只指向 old → 丢弃。"""
    import re

    if not isinstance(text, str):
        return text, False
    m = re.search(r"[:：]", text)
    left = text[:m.start()] if m else text
    rest = text[m.start():] if m else ""
    if old not in _rel_candidates(left):
        return text, False
    core = re.sub(r"[（(].*?[)）]", "", left).strip()
    parts = [p.strip() for p in re.split(r"[/、]", core) if p.strip()]
    if core == old or parts == [old]:
        return None, True
    if old in parts:
        kept = [p for p in parts if p != old]
        return ("/".join(kept) + rest, True) if kept else (None, True)
    new_left = re.sub(r"[（(]\s*" + re.escape(old) + r"\s*[)）]", "", left).strip()
    if new_left and new_left != left:
        return new_left + rest, True
    return None, True


def _check_expected_mtime(expected, path):
    """返回 (err_status, payload) 或 (None, None)。"""
    if expected is None:
        return None, None
    try:
        exp = float(expected)
    except (TypeError, ValueError):
        return 400, {"ok": False, "error": "expected_mtime 必须是数字"}
    disk = path.stat().st_mtime if path.exists() else None
    if disk is None or abs(float(disk) - exp) > 0.001:
        return 409, {
            "ok": False,
            "error": "盘上设定集已被改过（外部 Agent / 另一个窗口 / CLI），本次未写入",
            "mtime": disk,
            "hint": "点“刷新”看盘上版本，再决定要不要保存",
        }
    return None, None


def _check_expected_ov_mtime(expected, path):
    if expected is None:
        return None, None
    try:
        exp = float(expected)
    except (TypeError, ValueError):
        return 400, {"ok": False, "error": "expected_overrides_mtime 必须是数字"}
    disk = path.stat().st_mtime if path.exists() else None
    if disk is None or abs(float(disk) - exp) > 0.001:
        return 409, {
            "ok": False,
            "error": "盘上关系覆盖层已被改过（外部 Agent / 另一个窗口 / CLI），本次未写入",
            "mtime": disk,
            "hint": "点“重新读取”拿到盘上版本，再决定要不要保存",
        }
    return None, None


def _character_payload(setting, sp, alias_raw, ov_path, hint=""):
    ov_norm = _empty_relation_overrides()
    ov_mtime = None
    if ov_path.exists():
        raw = _read_json(ov_path)
        norm, why = _normalize_relation_overrides(raw)
        if norm is None:
            return 500, {"ok": False, "error": "relationOverrides.json 内容不合法：" + why}
        ov_norm = norm
        ov_mtime = ov_path.stat().st_mtime
    payload = {
        "ok": True,
        "setting": setting,
        "mtime": sp.stat().st_mtime,
        "alias": alias_raw if isinstance(alias_raw, dict) else {},
        "overrides": ov_norm,
        "overrides_mtime": ov_mtime,
    }
    if hint:
        payload["hint"] = hint
    return 200, payload


def handle_character_post(h, body):
    """POST /setting/character {op, ...} —— 在关系图上加/改名/删人物（写回 setting.json）。

    - op=add {name, expected_mtime?}
    - op=ensure {names:[...], expected_mtime?}      批量导入补人（已有的跳过）
    - op=rename {name, new_name, expected_mtime?, expected_overrides_mtime?}
    - op=delete {name, expected_mtime?, expected_overrides_mtime?}
    """
    if not isinstance(body, dict):
        return _bad("请求体必须是对象")
    op = str(body.get("op") or "").strip()
    if op not in ("add", "ensure", "rename", "delete"):
        return _bad("op 只能是 add / ensure / rename / delete")
    paths = _char_paths()
    sp, ov_path, alias_path, hist = (paths["setting"], paths["overrides"],
                                     paths["alias"], paths["history"])
    if not sp.exists():
        return 400, {"ok": False, "error": "还没有设定集（data/setting/setting.json 不存在）"}
    err, payload = _check_expected_mtime(body.get("expected_mtime"), sp)
    if err:
        return err, payload
    try:
        setting = _read_json(sp)
        if not isinstance(setting, dict):
            return 500, {"ok": False, "error": "setting.json 顶层不是对象"}
        chars = setting.get("characters")
        if not isinstance(chars, list):
            chars = []
            setting["characters"] = chars
        alias_raw = {}
        if alias_path.exists():
            loaded = _read_json(alias_path)
            alias_raw = loaded if isinstance(loaded, dict) else {}
        ov_raw = None
        if ov_path.exists():
            loaded_ov = _read_json(ov_path)
            if not isinstance(loaded_ov, dict):
                return 500, {"ok": False, "error": "relationOverrides.json 顶层不是对象"}
            ov_raw = loaded_ov
    except Exception as e:                                   # noqa: BLE001
        return 500, {"ok": False, "error": "读盘失败：%s: %s" % (type(e).__name__, str(e)[:160])}

    if op in ("add", "ensure"):
        if op == "add":
            names = [body.get("name")]
        else:
            names = body.get("names")
            if not isinstance(names, list):
                return _bad("names 必须是数组")
            if len(names) > 500:
                return _bad("names 一次最多 500 个")
        clean_names = []
        for raw_name in names:
            nm = _clean_char_name(raw_name)
            if nm is None:
                return _bad("name 必填且不超过 80 字")
            if nm not in clean_names:
                clean_names.append(nm)
        added = []
        for nm in clean_names:
            idx, _old = _find_char(chars, nm)
            if idx >= 0:
                if op == "add":
                    return 409, {"ok": False, "error": "设定集里已经有“%s”" % nm}
                continue
            if _alias_has_key(alias_raw, nm):
                if op == "add":
                    return 409, {"ok": False,
                                 "error": "“%s”是别名（正式名“%s”）" % (nm, alias_raw[nm])}
                continue
            chars.append({"name": nm, "role": "", "traits": [], "relations": [],
                          "locked": False})
            added.append(nm)
        if added:
            _backup_file(sp, hist, "setting")
            _write_json(sp, setting)
        return _character_payload(setting, sp, alias_raw, ov_path,
                                  hint=("已补进设定集：" + "、".join(added)) if added else "")

    name = _clean_char_name(body.get("name"))
    if name is None:
        return _bad("name 必填且不超过 80 字")
    idx, char = _find_char(chars, name)
    if idx < 0:
        return 404, {"ok": False, "error": "设定集里没有角色“%s”" % name}

    if op == "rename":
        new_name = _clean_char_name(body.get("new_name"))
        if new_name is None:
            return _bad("new_name 必填且不超过 80 字")
        if new_name == name:
            return _bad("旧名与新名相同")
        j, _other = _find_char(chars, new_name)
        if j >= 0:
            return 409, {"ok": False, "error": "设定集里已经有同名角色“%s”" % new_name}
        if _alias_has_key(alias_raw, new_name):
            return 409, {"ok": False,
                         "error": "“%s”是别名（正式名“%s”）" % (new_name, alias_raw[new_name])}
        err, payload = _check_expected_ov_mtime(body.get("expected_overrides_mtime"), ov_path)
        if err:
            return err, payload
        try:
            refs = 0
            for c in chars:
                if not isinstance(c, dict):
                    continue
                if str(c.get("name") or "").strip() == name:
                    c["name"] = new_name
                rels = c.get("relations")
                if isinstance(rels, list):
                    new_rels = []
                    changed = False
                    for r in rels:
                        if isinstance(r, str):
                            nr, ch = _rewrite_text_ref(r, name, new_name)
                            if ch:
                                changed = True
                                refs += 1
                            new_rels.append(nr)
                        elif isinstance(r, dict):
                            if _rewrite_dict_ref(r, name, new_name):
                                changed = True
                                refs += 1
                            new_rels.append(r)
                        else:
                            new_rels.append(r)
                    if changed:
                        c["relations"] = new_rels
            alias_changed = False
            for k, v in list(alias_raw.items()):
                if isinstance(v, str) and v.strip() == name:
                    alias_raw[k] = new_name
                    alias_changed = True
            ov_changed = False
            ov_norm = None
            if ov_raw is not None:
                for key in ("links", "extra_links"):
                    items = ov_raw.get(key)
                    if not isinstance(items, list):
                        continue
                    kept = []
                    for e in items:
                        if not isinstance(e, dict):
                            kept.append(e)
                            continue
                        for side in ("source", "target"):
                            if isinstance(e.get(side), str) and e[side].strip() == name:
                                e[side] = new_name
                                ov_changed = True
                        if str(e.get("source") or "").strip() == str(e.get("target") or "").strip():
                            ov_changed = True
                            continue
                        kept.append(e)
                    ov_raw[key] = kept
                nodes = ov_raw.get("nodes")
                if isinstance(nodes, list):
                    for n in nodes:
                        if isinstance(n, dict) and isinstance(n.get("name"), str) \
                                and n["name"].strip() == name:
                            n["name"] = new_name
                            ov_changed = True
                if ov_changed:
                    ov_norm, why = _normalize_relation_overrides(ov_raw)
                    if ov_norm is None:
                        return 500, {"ok": False,
                                     "error": "改名后覆盖层不合法：" + why}
            # 先全部校验完再写；备份在写前
            _backup_file(sp, hist, "setting")
            if alias_changed:
                _backup_file(alias_path, hist, "alias")
            if ov_changed:
                _backup_file(ov_path, hist, "relationOverrides")
            _write_json(sp, setting)
            if alias_changed:
                _write_json(alias_path, alias_raw)
            if ov_changed and ov_norm is not None:
                _write_json(ov_path, ov_norm)
        except Exception as e:                               # noqa: BLE001
            return 500, {"ok": False, "error": "改名失败：%s: %s" % (type(e).__name__, str(e)[:160])}
        return _character_payload(setting, sp, alias_raw, ov_path,
                                  hint="已改名为“%s”；同步改写 %d 条关系引用。出场统计仍按旧名，点“刷新出场数据”重算。"
                                       % (new_name, refs))

    # op == "delete"
    if _is_locked(char):
        return 409, {"ok": False,
                     "error": "“%s”带 locked（设定集里写死的约束），不能在关系图上删除；请到角色页签处理"
                              % name}
    err, payload = _check_expected_ov_mtime(body.get("expected_overrides_mtime"), ov_path)
    if err:
        return err, payload
    try:
        chars.pop(idx)
        refs = 0
        for c in chars:
            if not isinstance(c, dict):
                continue
            rels = c.get("relations")
            if not isinstance(rels, list):
                continue
            kept = []
            changed = False
            for r in rels:
                if isinstance(r, str):
                    nr, ch = _remove_text_ref(r, name)
                    if ch:
                        changed = True
                        refs += 1
                    if nr is not None:
                        kept.append(nr)
                elif isinstance(r, dict):
                    hit = any(isinstance(r.get(k), str) and r.get(k).strip() == name
                              for k in _REL_OTHER_KEYS)
                    if hit:
                        changed = True
                        refs += 1
                    else:
                        kept.append(r)
                else:
                    kept.append(r)
            if changed:
                c["relations"] = kept
        alias_changed = False
        alias_out = {}
        for k, v in alias_raw.items():
            if isinstance(v, str) and v.strip() == name:
                alias_changed = True
                continue
            alias_out[k] = v
        alias_raw = alias_out
        ov_changed = False
        ov_norm = None
        if ov_raw is not None:
            for key in ("links", "extra_links"):
                items = ov_raw.get(key)
                if not isinstance(items, list):
                    continue
                kept = []
                for e in items:
                    if isinstance(e, dict) and (
                            str(e.get("source") or "").strip() == name
                            or str(e.get("target") or "").strip() == name):
                        ov_changed = True
                        continue
                    kept.append(e)
                ov_raw[key] = kept
            nodes = ov_raw.get("nodes")
            if isinstance(nodes, list):
                kept_nodes = []
                for n in nodes:
                    if isinstance(n, dict) and isinstance(n.get("name"), str) \
                            and n["name"].strip() == name:
                        ov_changed = True
                        continue
                    kept_nodes.append(n)
                ov_raw["nodes"] = kept_nodes
            if ov_changed:
                ov_norm, why = _normalize_relation_overrides(ov_raw)
                if ov_norm is None:
                    return 500, {"ok": False, "error": "删人后覆盖层不合法：" + why}
        _backup_file(sp, hist, "setting")
        if alias_changed:
            _backup_file(alias_path, hist, "alias")
        if ov_changed:
            _backup_file(ov_path, hist, "relationOverrides")
        _write_json(sp, setting)
        if alias_changed:
            _write_json(alias_path, alias_raw)
        if ov_changed and ov_norm is not None:
            _write_json(ov_path, ov_norm)
    except Exception as e:                                   # noqa: BLE001
        return 500, {"ok": False, "error": "删除失败：%s: %s" % (type(e).__name__, str(e)[:160])}
    return _character_payload(setting, sp, alias_raw, ov_path,
                              hint="已从设定集删除“%s”，并清掉 %d 条指向 TA 的关系引用。出场统计请点“刷新出场数据”重算。"
                                   % (name, refs))

# 本模块负责的端点（供自检与文档）
ROUTES = (
    ("GET", "/setting/conflicts", handle_setting_conflicts),
    ("GET", "/setting/canon", handle_setting_canon),
    ("POST", "/setting/status", handle_setting_status),
    ("GET", "/setting/provenance", handle_setting_provenance),
    ("GET", "/setting/names", handle_setting_names),
    ("GET", "/setting/interaction", handle_setting_interaction),
    ("GET", "/setting/stale", handle_setting_stale),
    ("GET", "/setting/impact", handle_setting_impact),
    ("POST", "/setting/stale/link", handle_setting_stale_link),
    ("POST", "/setting/stale/review", handle_setting_stale_review),
    ("POST", "/setting/save", handle_setting_save),
    ("GET", "/setting/relation_overrides", handle_relation_overrides_get),
    ("POST", "/setting/relation_overrides", handle_relation_overrides_post),
    ("GET", "/setting/graph_positions", handle_graph_positions_get),
    ("POST", "/setting/graph_positions", handle_graph_positions_post),
    ("POST", "/setting/character", handle_character_post),
    # 人工分歧的裁决（2026-11-14）：摆事实谁都能写，签字只有作者。
    ("POST", "/setting/conflict/resolve", handle_conflict_resolve),
    ("GET", "/setting/decision_ledger", handle_decision_ledger),
)
