# -*- coding: utf-8 -*-
"""判定引擎域（0.7.17）：回测 / 报告 / 单章缺陷单 / 事件勾选 / 逐句裁定 / 口径。

## 端点

| 端点 | 作用 | 花钱 |
|---|---|---|
| `GET /judge/report` | 最近一次回测的总账（不重跑、不写盘） | 否 |
| `POST /judge/run` | 全量回测（只读 raw）→ 写 records.json | 否 |
| `GET /judge/chapter?n=` | 单章：缺陷单 + 原文 + 档位 + 三稿对照 | 否 |
| `GET /judge/events?chapter=` | 作者勾选记录 | 否 |
| `POST /judge/events` | 作者勾“这章发生了几件事”（**唯一硬门，GUI-only**） | 否 |
| `POST /judge/sentence` | 逐句裁定（打中了/没打中/拿不准 + 理由） | 否 |
| `GET /judge/caliber` | 口径登记表 + 版本 + 消费方 + **产出方** | 否 |
| `POST /judge/caliber` | 改口径（产新版本，旧版进 history） | 否 |
| `POST /judge/caliber/upgrade` | 补登记产出方/新判据（M4 迁移，产新版本） | 否 |
| `GET /judge/feelings?chapter=` | 第三条证据：模型候选 + 作者终裁状态 | 否 |
| `POST /judge/feelings/propose` | 模型提案（**只收证据，越层自裁 400**） | 否 |
| `POST /judge/feelings/settle` | 作者终裁（**GUI-only**：采纳/推翻/驳回） | 否 |
| `GET /judge/destroy?n=` | 三稿对照（哪一步把 6000 字削到 2000） | 否 |

## 三条纪律

1. **零 token**：本域不构造任何模型客户端；回测只读盘。
2. 路径一律 `api.ROOT / ...`（`--root` 场景不许读错项目）。
3. 写判定结果只走 `records.save()` 一个出口（F13）。
"""
import json

import nf_api as api
from utils.judge import backtest as B
from utils.judge import caliber as C
from utils.judge import destroy as D
from utils.judge import feelings as F
from utils.judge import records as R
from utils.judge import rules as RU
from utils.judge import verdict as V


def _book_name():
    try:
        from utils.project_config import get_project_config
        cfg = get_project_config() or {}
        return ((cfg.get("book") or {}).get("name") or "").strip()
    except Exception:                                          # noqa: BLE001
        return ""


def _query(h):
    """查询串（与 nf_api 分发器同一份 parse_qs）。"""
    qs = h.path.split("?", 1)[1] if "?" in h.path else ""
    return api.parse_qs(qs)


def handle_judge_report(h):
    """最近一次回测的总账（GUI 首屏）。没跑过 → exists:false，不假装有结论。"""
    try:
        doc = R.load(api.ROOT)
        run = R.latest_run(doc)
        cal = C.load(api.ROOT)
        cal_info = {"version": (cal or {}).get("version"),
                    "fingerprint": (cal or {}).get("fingerprint"),
                    "updated_at": (cal or {}).get("updated_at"),
                    "calibrated": (cal or {}).get("calibrated", False)}
        # B2：整本否掉是**作者判断**，与有没有跑过回测无关 —— 两个分支都要带，
        # 否则“没跑过回测就否掉整本”时界面看不到横幅（第一版就这么漏了）。
        _author = doc.get("author") or {}
        _br = {"book_reject": _author.get("book_reject"),
               "book_reject_history": _author.get("book_reject_history") or []}
        # M4：第三条证据的产出方与进度（模型提了几条 / 作者裁了几条）。
        # 报告页必须看得见 —— 看不见的“覆盖面最全”等于没做。
        _third = F.summary(api.ROOT)
        _prod = {"rules": 0, "model": 0, "author": 0, "missing": []}
        for c in (cal or {}).get("criteria") or []:
            p = c.get("producer")
            if p in _prod:
                _prod[p] += 1
            else:
                _prod["missing"].append(c.get("id"))
        if not run:
            return 200, {"ok": True, "exists": False, "caliber": cal_info,
                         "notices": [B.NOTICE_BACKTEST, B.NOTICE_NO_ARTIFACT],
                         "message": "还没有回测记录 —— 点“重跑判定”生成第一份",
                         "third_evidence": _third, "producers": _prod,
                         **_br}
        return 200, {
            "ok": True, "exists": True, "run": run, "caliber": cal_info,
            "notices": [B.NOTICE_BACKTEST, B.NOTICE_NO_ARTIFACT],
            "evidence": run.get("evidence") or {},
            "object_changed": run.get("object_changed") or [],
            "author_events": (doc.get("author") or {}).get("events") or {},
            # B2：整本否掉的记录（含历史）。报告页据此显示横幅 + 撤销按钮。
            "book_reject": (doc.get("author") or {}).get("book_reject"),
            "book_reject_history":
                (doc.get("author") or {}).get("book_reject_history") or [],
            "stale": bool(run.get("caliber_fingerprint")
                          and cal_info["fingerprint"]
                          and run["caliber_fingerprint"] != cal_info["fingerprint"]),
            "third_evidence": _third,
            "producers": _prod,
        }
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_judge_run(h, body):
    """全量回测（零 token）。跑完写 records.json 一个文件。"""
    try:
        rep = B.run(api.ROOT, book_name=_book_name())
        if not rep.get("ok"):
            return 400, {"ok": False, "error": rep.get("error")}
        return 200, rep
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_judge_outline(h):
    """单章判定摘要（2026-11-29，F2）：按**当前层**正文跑规则，只回可定位的命中。

    为什么不在界面里现算，也不直接复用 `GET /judge/chapter`：
      - `GET /judge/chapter` **只读 raw 稿**（回测口径固定 raw），而阅读态可能在
        refined / checked 层 —— 拿 raw 的段号去标 refined 的段落，会整体错位；
      - 在 Vue 里再实现一遍判据 = 两套规则两份漂移，这正是本仓反复踩的坑。
    所以这里对“界面正在读的那一层”跑**同一份** `rules.analyze_chapter`，
    段号天然与阅读态同源（两边都走空行分段）。

    返回只含可定位字段，不带档位/结论 —— 标记只回答“哪一段、什么问题”，
    判定结论归判定页。
    """
    try:
        q = _query(h)
        try:
            n = int((q.get("n") or ["0"])[0])
        except (TypeError, ValueError):
            return 400, {"ok": False, "error": "n 必填且为章节号"}
        if n < 1:
            return 400, {"ok": False, "error": "n 必填且为章节号"}
        layer = str((q.get("layer") or [""])[0] or "").strip()
        if layer and layer not in ("raw", "checked", "refined"):
            return 400, {"ok": False, "error": "layer 须为 raw / checked / refined"}
        root = api.ROOT
        # 没指定层就用与批注同一套“当前层”判定（refined > checked > raw）
        if not layer:
            for cand in ("refined", "checked", "raw"):
                if (root / "data" / "chapters" / cand / ("%02d.md" % n)).exists():
                    layer = cand
                    break
            else:
                layer = "raw"
        p = root / "data" / "chapters" / layer / ("%02d.md" % n)
        if not p.exists():
            # layer 的内部名要翻成人话再给用户看（2026-12-02）：
            # 直接拼 `refined` 会在界面上显示“第 1 章的 refined 稿不存在”。
            _LBL = {"raw": "原稿", "checked": "检查稿", "refined": "润色稿"}
            return 404, {"ok": False,
                         "error": "第 %d 章的%s还没生成" % (n, _LBL.get(layer, layer))}
        body_text = p.read_text(encoding="utf-8")
        cal_doc = C.load(root)
        ok, why = C.require_ready(cal_doc)
        if not ok:
            # 口径没就绪 = 判据不成立。**不假装零命中**，让界面明说为什么没有标记。
            return 200, {"ok": True, "chapter": n, "layer": layer,
                         "marks": [], "ready": False, "reason": why}
        vals = C.values(cal_doc)
        analysis = RU.analyze_chapter(body_text, None, n, vals)
        marks = []
        for d in analysis.get("defects") or []:
            pi = d.get("paragraph_index")
            if not isinstance(pi, int):
                continue
            # ⚠️ 段号基准换算（2026-11-29 实测）：判定域 `iter_sentences` 产出的
            # `paragraph_index` 是 **1 起**（见 utils/judge/text.py:68），而批注域
            # （refine_paragraph / annotations）和前端阅读态数组下标都是 **0 起**。
            # 直接把 1 起的值当数组下标用，整章标记会向下错位一段。
            # 这里统一转成 0 起再出门，并在返回体里带上 base=0 说清楚 ——
            # 让调用方不必猜（judge 自己的缺陷单仍保持 1 起，那是它的历史口径）。
            if pi >= 1:
                marks.append({
                    "para_index": pi - 1,          # 0 起，可直接当数组下标
                    "para_no": pi,                 # 1 起，给人看的段号
                    "rule_id": d.get("rule_id") or "",
                    "rule_name": d.get("rule_name") or "",
                    "sentence": d.get("sentence") or "",
                    "why": d.get("why") or "",
                    "fix_type": d.get("fix_type") or "",
                })
        return 200, {"ok": True, "chapter": n, "layer": layer,
                     "marks": marks, "ready": True, "base": 0,
                     "total": len(marks),
                     "hint": "这些是机器判据在正文里命中的位置；是否要改由你定。"}
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_judge_chapter(h):
    """单章详情：缺陷单（可定位）+ 原文分段 + 档位 + 三稿对照。"""
    try:
        q = _query(h)
        n = int((q.get("n") or ["0"])[0])
        root = api.ROOT
        raw_p = root / B.RAW_DIR / ("%02d.md" % n)
        if not raw_p.exists():
            return 404, {"ok": False, "error": "没有第 %d 章的 raw 稿（%s）" % (n, B.RAW_DIR)}
        body_text = raw_p.read_text(encoding="utf-8")
        outline_p = root / B.OUTLINE_DIR / ("%02d.md" % n)
        outline = outline_p.read_text(encoding="utf-8") if outline_p.exists() else ""
        cal_doc = C.load(root)
        ok, why = C.require_ready(cal_doc)
        if not ok:
            return 400, {"ok": False, "error": why}
        vals = C.values(cal_doc)
        analysis = RU.analyze_chapter(body_text, outline, n, vals)
        cp = root / B.CHECKED_DIR / ("%02d.md" % n)
        rp = root / B.REFINED_DIR / ("%02d.md" % n)
        d = D.compare(body_text,
                      cp.read_text(encoding="utf-8") if cp.exists() else None,
                      rp.read_text(encoding="utf-8") if rp.exists() else None, vals)
        author = R.get_events(root, n)
        verdict = V.decide(analysis, d, author, vals)
        sentences = R.sentence_verdicts(root, n)
        paras = [{"paragraph_index": i + 1, "text": t}
                 for i, t in enumerate(RU.T.paragraphs(body_text))]
        events = analysis["outline"]["events"]
        _a_checked = set((author or {}).get("checked") or [])
        _a_rejected = set((author or {}).get("rejected") or [])
        _a_cls = (author or {}).get("classes") or {}
        _a_ev = (author or {}).get("evidences") or {}
        ev_rows = []
        for i, ev in enumerate(events):
            ev_rows.append({"n": i + 1, "text": ev,
                            "checked": bool(i in _a_checked),
                            "rejected": bool(i in _a_rejected),
                            "class": _a_cls.get(str(i)),
                            "evidence": _a_ev.get(str(i)) or "",
                            # 计入下限 = 勾了 + 分了类 + 有证据句（R24 AC-24-2）
                            "counted": bool(i in _a_checked and _a_cls.get(str(i))
                                            and _a_ev.get(str(i)))})
        return 200, {
            "ok": True, "chapter": n, "verdict": verdict, "author": author,
            "defects": analysis["defects"], "counts": analysis["counts"],
            "metrics": analysis["metrics"], "outline_events": ev_rows,
            "event_hint": RU.similar_events_hint(events),
            "event_min": int(vals.get("J12", 2)),
            # 分类表是**作者在口径表里定的**（J22），不是代码里的常量。
            # source=legacy 说明老口径还没补登记；界面据此说“去改标准里补”。
            "event_classes": C.event_classes(cal_doc)[0],
            "event_class_source": C.event_classes(cal_doc)[1],
            "density": analysis["outline"]["density"],
            "landing": analysis["outline"]["landing"],
            "destroy": d, "paragraphs": paras,
            "sentence_verdicts": sentences,
            # M4：模型先出的第三条证据（本报告由 feelings 供，作者在此页终裁）
            "third_evidence": F.snapshot(root, n),
            "notices": [B.NOTICE_BACKTEST, B.NOTICE_NO_ARTIFACT],
            "caliber": {"version": cal_doc.get("version"),
                        "fingerprint": cal_doc.get("fingerprint")},
        }
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_judge_events_get(h):
    """作者勾选记录。`?chapter=n` 单章；`?chapter=n&outline=1` 附带**章纲事件**（给分章页用）。

    ## 为什么要 `outline=1`

    分章页（`ChapterBlueprint`）只想知道“这章章纲有哪几条事件、我勾了没”，
    不该为此跑一遍完整分析（`/judge/chapter` 会算三稿对照、骨架命中、缺陷单）。
    所以这里给一条**轻读**：解析章纲 + 读作者记录，零分析。
    """
    try:
        q = _query(h)
        ch = (q.get("chapter") or [None])[0]
        want_outline = str((q.get("outline") or ["0"])[0]).strip() in ("1", "true", "yes")
        if ch:
            n = int(ch)
            payload = {"ok": True, "chapter": n,
                       "events": R.get_events(api.ROOT, n)}
            if want_outline:
                outline_p = api.ROOT / B.OUTLINE_DIR / ("%02d.md" % n)
                text = outline_p.read_text(encoding="utf-8") if outline_p.exists() \
                    else ""
                evs = RU.outline_events(text)
                author = payload["events"] or {}
                checked = set(author.get("checked") or [])
                cls = author.get("classes") or {}
                evd = author.get("evidences") or {}
                rejected = set(author.get("rejected") or [])
                payload["outline_events"] = [
                    {"n": i + 1, "text": e, "checked": i in checked,
                     # “明确判定不算一件事”（R24 AC-24-5 的"4 条全部有归属"）
                     "rejected": i in rejected,
                     "class": cls.get(str(i)), "evidence": evd.get(str(i)) or "",
                     "counted": bool(i in checked and cls.get(str(i))
                                     and evd.get(str(i)))}
                    for i, e in enumerate(evs)]
                payload["judged"] = len(set(checked) | rejected)
                payload["total_events"] = len(evs)
                payload["event_hint"] = RU.similar_events_hint(evs)
                payload["event_min"] = int(
                    C.values(C.load(api.ROOT)).get("J12", 2))
                payload["event_classes"] = C.event_classes(C.load(api.ROOT))[0]
                payload["event_class_source"] = C.event_classes(C.load(api.ROOT))[1]
            return 200, payload
        return 200, {"ok": True,
                     "events": (R.load(api.ROOT).get("author") or {}).get("events") or {}}
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_judge_events_set(h, body):
    """作者勾选（F03b）：唯一硬门。GUI-only —— 外部 Agent 不得替作者数事件。"""
    try:
        ch = int((body or {}).get("chapter") or 0)
        if ch <= 0:
            return 400, {"ok": False, "error": "chapter 必填"}
        checked = (body or {}).get("checked") or []
        classes = (body or {}).get("classes") or {}
        ev = R.set_events(api.ROOT, ch, checked, classes,
                          (body or {}).get("evidence") or "",
                          (body or {}).get("evidences") or {},
                          (body or {}).get("rejected") or [],
                          (body or {}).get("total"))
        return 200, {"ok": True, "events": ev}
    except ValueError as e:
        # 分类名不在作者自己的分类表里（典型：改标准删了一类，旧界面还拿着它）
        return 400, {"ok": False, "error": str(e)}
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_judge_sentence(h, body):
    try:
        ok, payload = R.set_sentence(
            api.ROOT, int((body or {}).get("chapter") or 0),
            int((body or {}).get("paragraph_index") or 0),
            (body or {}).get("sentence") or "", (body or {}).get("feeling") or "",
            (body or {}).get("reason") or "")
        if not ok:
            return 400, {"ok": False, "error": payload.get("error")}
        return 200, {"ok": True, "verdict": payload}
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_judge_caliber(h):
    try:
        doc = C.load(api.ROOT)
        if not doc:
            return 500, {"ok": False, "error": "判定标准文件读不出来"}
        return 200, {"ok": True, "version": doc.get("version"),
                     "fingerprint": doc.get("fingerprint"),
                     "updated_at": doc.get("updated_at"),
                     "calibrated": doc.get("calibrated", False),
                     "criteria": C.describe(doc),
                     "empty": C.empty_criteria(doc),
                     # M4：老工作区的表没有产出方 —— 明说“缺什么、要不要补”，
                     # 不在读盘时偷偷写（改口径只有 POST 一条路，产新版本）
                     "needs_upgrade": C.needs_upgrade(doc),
                     "third_evidence": C.third_evidence(doc),
                     "history": [{"version": x.get("version"),
                                  "superseded_at": x.get("superseded_at")}
                                 for x in (doc.get("history") or [])]}
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_judge_caliber_upgrade(h, body):
    """M4 迁移：给老口径补 `producer`/`settled_by`，补新登记的判据（J15）。

    为什么是显式按钮而不是读盘自动顶上：口径模块的铁律是“判定时只读登记表”，
    自动顶替会让“表里没写”看起来像“表里写了”。见 caliber.upgrade 的说明。
    """
    try:
        ok, d = C.upgrade(api.ROOT, by=(body or {}).get("by") or "GUI（补登记产出方）")
        if not ok:
            return 400, {"ok": False, "error": d.get("error")}
        return 200, d
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_judge_feelings_get(h):
    """第三条证据：模型候选 + 作者终裁状态（`?chapter=n` 取单章）。"""
    try:
        q = _query(h)
        ch = (q.get("chapter") or [None])[0]
        n = int(ch) if ch else None
        return 200, F.snapshot(api.ROOT, n)
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_judge_feelings_propose(h, body):
    """模型提案（Agent 可调用）：只收证据，越层自裁 400、一条都不落盘。"""
    try:
        body = body or {}
        ok, payload = F.assert_no_overreach(body)
        if not ok:
            return 400, {"ok": False,
                         "error": "越层：模型不得在提案里写 %s —— 那是作者终裁的位置"
                                  % "、".join(payload)}
        ok, res = F.propose(api.ROOT, body.get("chapter"), body.get("items") or [],
                            model=str(body.get("model") or ""),
                            note=str(body.get("note") or ""))
        return (200 if ok else 400), res
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_judge_feelings_settle(h, body):
    """作者终裁（GUI-only）：采纳 / 推翻 / 驳回。外部 Agent 不得代签。"""
    try:
        body = body or {}
        ok, res = F.settle(api.ROOT, body.get("chapter"),
                           body.get("decisions") or [],
                           by=str(body.get("by") or "作者"))
        return (200 if ok else 400), res
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_judge_caliber_set(h, body):
    try:
        changes = (body or {}).get("set") or {}
        if not isinstance(changes, dict) or not changes:
            return 400, {"ok": False, "error": "set 必须是 {判据id: 新值}"}
        ok, d = C.update(api.ROOT, changes, by=(body or {}).get("by") or "GUI")
        if not ok:
            return 400, {"ok": False, "error": d.get("error")}
        # ── 反向联动 chapter.target_words（2026-11-29，问卷 S2=A：“用户设定的是多少就是多少”）
        #
        # 为什么两个方向都要联：只做 /config/target_words → caliber 单向同步的话，
        # 用户在“判定 → 改标准”里改了 J01/J02，写作/合格门那边又不动 —— 两把尺照样分家，
        # 只是换了个分家的方向。S2 的验收线写的是“选 A 后只要还有任意一处判定按旧值算即为违约”。
        #
        # 只有 J01 与 J02 **同时**改了才动 config：单独改一条时，另一个边界要填什么
        # 不该由我猜（J01=6000 而 J02 仍是 7200 与 J01=6000 而 J02 该变多少，答案不同）。
        tw_sync = {"ok": True, "detail": "未涉及"}
        pair = {k: changes.get(k) for k in ("J01", "J02")}
        if pair["J01"] is not None and pair["J02"] is not None:
            try:
                from utils.config_io import set_section_scalars
                cur_cfg = api.load_all()[0] or {}
                cur_tw = ((cur_cfg.get("chapter") or {}).get("target_words")) or []
                new_tw = [int(pair["J01"]), int(pair["J02"])]
                if [int(x) for x in (cur_tw or [])] == new_tw:
                    tw_sync = {"ok": True, "detail": "字数区间本来就是这两个数（不重写）"}
                else:
                    sys_yaml = api.ROOT / "config" / "system.yaml"
                    w_ok, w_msg = set_section_scalars(("chapter",), {"target_words": new_tw},
                                                      path=sys_yaml)
                    tw_sync = ({"ok": True, "detail": "字数区间已同步为 %d-%d" % tuple(new_tw)}
                               if w_ok else
                               {"ok": False, "detail": "字数区间没同步：" + str(w_msg)[:160]})
            except Exception as e:                            # noqa: BLE001
                tw_sync = {"ok": False,
                           "detail": "字数区间没同步：" + type(e).__name__ + ": " + str(e)[:140]}
        elif pair["J01"] is not None or pair["J02"] is not None:
            tw_sync = {"ok": True,
                       "detail": "只改了 %s 一条，未动字数区间（两个边界要一起给才同步）"
                                 % ("J01" if pair["J01"] is not None else "J02")}
        if isinstance(d, dict):
            d["word_sync"] = tw_sync
        return 200, d
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_judge_destroy(h):
    try:
        q = _query(h)
        n = int((q.get("n") or ["0"])[0])
        root = api.ROOT
        raw_p = root / B.RAW_DIR / ("%02d.md" % n)
        if not raw_p.exists():
            return 404, {"ok": False, "error": "没有第 %d 章的 raw 稿" % n}
        cp = root / B.CHECKED_DIR / ("%02d.md" % n)
        rp = root / B.REFINED_DIR / ("%02d.md" % n)
        cal = C.load(root)
        raw_text = raw_p.read_text(encoding="utf-8")
        chk_text = cp.read_text(encoding="utf-8") if cp.exists() else None
        ref_text = rp.read_text(encoding="utf-8") if rp.exists() else None
        d = D.compare(raw_text, chk_text, ref_text, C.values(cal) if cal else {})
        out = {"ok": True, "chapter": n, "destroy": d}
        # I6 三栏对照（2026-10-31）：只有 `text=1` 才回正文全文。
        # 默认不带：一页三份 6000 字正文 ≈ 18000 字符，而绝大多数调用只想知道
        # "删了多少字"（`shrink` 那几个数）。要正文的界面才付这份体积。
        if str((q.get("text") or ["0"])[0]).lower() in ("1", "true", "yes"):
            out["texts"] = {"raw": raw_text, "checked": chk_text, "refined": ref_text}
        return 200, out
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_judge_caliber_preview(h, body):
    """R06：改口径前的影响面预览（受影响章数 / 预计转不合格 / 需重录条数）。"""
    try:
        changes = (body or {}).get("set") or {}
        return 200, B.preview(api.ROOT, changes)
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_judge_artifact(h):
    """R07：成品 docx 与源稿一致性（字数 + 时间两项凭据）。"""
    try:
        from utils.judge import artifact as A
        return 200, dict({"ok": True}, **A.status(api.ROOT))
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_book_reject_set(h, body):
    """B2：作者否掉整本（`{reason}`）。理由必填 —— 这是要留档的决定。

    GUI-only 的同类：它和事件勾选、逐句裁定一样是**作者的判断**，
    外部 Agent 可以读（report 里带），不可以代替签字。
    """
    try:
        ok, payload = R.set_book_reject(api.ROOT, (body or {}).get("reason"))
        if not ok:
            return 400, {"ok": False, "error": payload.get("error")}
        return 200, {"ok": True, "book_reject": payload,
                     "message": "已记下：整本否掉（理由已留档，可撤销）"}
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_book_reject_clear(h, body):
    """撤销否掉（作者改主意）。旧记录进 history，不删除。"""
    try:
        ok, payload = R.clear_book_reject(api.ROOT)
        if not ok:
            return 400, {"ok": False, "error": payload.get("error")}
        return 200, {"ok": True, "cleared": payload, "message": "已撤销“整本否掉”"}
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_book_archive(h, body):
    """B2 延伸（2026-10-31）：“整本否掉”之后的一键**归档** —— 不是一键清除。

    ## 为什么是归档而不是清理

    用户原话：“直接一键清理产物风险太高。归档之后是用户自己的事情，
    我们已经做到了保护措施。”——完全同意，而且这个仓库里早有同样的教训
    （方寸那次：把\"清 release 目录\"顺手改成搬出工作区，理由是\"顺手治本\"）。

    所以这里只做一件事：把当前工作区整本搬进 `data/books/<书名>/`
    （复用 `switch_book.archive`：先打 before-import 快照 → 搬 → 失败可回退），
    工作区变空。**不删任何东西**。想彻底删掉，是作者在“项目”页对某份归档
    自己点删除（那条路径还进系统回收站）。归档之后怎么办是人的决定。

    归档原因写进 `_meta.json` 的 `why`：优先取本次传入的理由，
    其次取 `records.json` 里“整本否掉”的那条理由 —— 半年后翻归档列表时，
    看得见“这本当初为什么被放进来”，而不是只有一个书名和日期。
    """
    try:
        body = body or {}
        # 归档会搬空工作区（含 config/ 与 materials/），必须显式确认。
        # 这不是"确认弹窗的形式主义"：漏了它，任何一次误点都会让工作区看着"全没了"。
        if not body.get("confirm"):
            return 400, {"ok": False,
                         "error": "归档会搬空当前工作区，需带 confirm=true"}
        import switch_book as sb
        name = str(body.get("name") or "").strip() or _book_name()
        if not name:
            return 400, {"ok": False,
                         "error": "无法确定书名（project.yaml 的 book.name 为空）"}
        why = str(body.get("reason") or "").strip()
        if not why:
            br = R.get_book_reject(api.ROOT) or {}
            why = str(br.get("reason") or "").strip()
        if not why:
            why = "作者在判定页一键归档"
        ok, msg = sb.archive(name, yes=True,
                             force=bool(body.get("force")), reason=why)
        rel = "data/books/" + sb.sanitize(name)
        if not ok:
            return 400, {"ok": False, "error": msg}
        return 200, {"ok": True, "name": name, "path": rel, "why": why,
                     "message": msg,
                     "next": "工作区已清空。这本书是“搬走”不是“删掉”——"
                             "在“项目”页可以恢复，或由你决定是否删除归档。"}
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_judge_export(h, body):
    """导出缺陷单（显式动作）：重跑一次判定并落 output/judge_report.md。"""
    try:
        rep = B.run(api.ROOT, book_name=_book_name())
        if not rep.get("ok"):
            return 400, {"ok": False, "error": rep.get("error")}
        out = B.export_markdown(rep, api.ROOT)
        rel = str(out.relative_to(api.ROOT)).replace("\\", "/")
        return 200, {"ok": True, "path": rel, "run_id": rep.get("run_id")}
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


ROUTES = [
    ("GET", "/judge/report", handle_judge_report),
    ("POST", "/judge/run", handle_judge_run),
    ("GET", "/judge/chapter", handle_judge_chapter),
    ("GET", "/judge/events", handle_judge_events_get),
    ("POST", "/judge/events", handle_judge_events_set),
    ("POST", "/judge/sentence", handle_judge_sentence),
    ("GET", "/judge/caliber", handle_judge_caliber),
    ("POST", "/judge/caliber", handle_judge_caliber_set),
    ("POST", "/judge/caliber/upgrade", handle_judge_caliber_upgrade),
    ("GET", "/judge/feelings", handle_judge_feelings_get),
    ("POST", "/judge/feelings/propose", handle_judge_feelings_propose),
    ("POST", "/judge/feelings/settle", handle_judge_feelings_settle),
    ("POST", "/judge/caliber/preview", handle_judge_caliber_preview),
    ("GET", "/judge/destroy", handle_judge_destroy),
    ("GET", "/judge/artifact", handle_judge_artifact),
    ("POST", "/judge/export", handle_judge_export),
    ("POST", "/judge/book_reject", handle_book_reject_set),
    ("POST", "/judge/book_reject/clear", handle_book_reject_clear),
    ("POST", "/judge/book_archive", handle_book_archive),
]
