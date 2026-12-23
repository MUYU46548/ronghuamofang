# -*- coding: utf-8 -*-
"""运行时域（GET 读侧）：后台任务查询、审查/校对报告、提示词模板、预估、节奏、章节历史。

## 这几个端点为什么归一类

它们都是**“查一个已经算好的东西”**：job 状态、报告 JSON、模板正文、
token 预估、拆书产物、章节备份列表。没有一个是写操作，
且都只读项目内的既有产物（路径一律经 `api.ROOT` 解析）。

## 路径统一走 `api.ROOT`（2026-09-20 修）

本模块的 `/review/report`、`/proofread/report`、`/book/pacing` 历史上用的是
**相对路径** `Path("data/...")`，即依赖进程 CWD；而 `/chapters/history` 等
用的是 `api.ROOT / ...`。两种语义并存，在 `--root` 场景下会**静默读错项目**：

    cwd = 书本A（有 review_report.json）
    --root 书本B（没有该文件）
    → GET /review/report 返回 200 且内容是**书本A**的数据

生产环境（Electron）恰好没暴露它，因为主进程是 `spawn(..., {cwd: ws})` 且
同时传 `--root ws` —— CWD 与 ROOT 相等。但 `--root` 这个参数的存在本身
就说明设计允许两者不同，所以这是个**潜伏缺陷**：一旦有人真的用它指向别的
书档，读到的是 CWD 的书。

现已全部改为 `api.ROOT / ...`。注意：Electron 场景 CWD==ROOT，**行为不变**；
测试用临时根时 CWD 也是临时根，同样不变。由“第 7 节．无相对路径 IO”守护。

## /prompts/get 的白名单

`api.prompt_path(name)` 是唯一入口：只放行 `prompts/stage[1-7]_*.md`，
挡住子目录与 `../`。**不能**在这里另写一份路径拼接——
白名单只能有一个实现，否则两处会漂移。
"""
import nf_api as api
import json
from pathlib import Path


def _p(h):
    """路径（去掉 query 与尾部 `/`），与 `do_GET` 里那个 `p` 完全同源。

    域模块**不重算** `h.path.split("?")[0].rstrip("/")`，而是走这里，
    因为“p 是怎么来的”只该有一个定义——否则哪天 nf_api 改了归一化规则，
    这里会静默漂移，表现为“某些带斜杠的路径 404”。
    """
    return api.norm_path(h)


def handle_jobs(h):
    """后台任务状态（?/jobs/<id>）。

    与 `/state.current_job` 的区别：这里按 id 查**任意**任务，
    前端可同时跟踪多个（比如一边跑 stage4 一边跑校对）。
    """
    jid = _p(h)[len("/jobs/"):]
    job = api.JOBS.get(jid)
    if not job:
        return 404, {"error": "job 不存在: " + jid}
    return 200, job


def handle_review_report(h):
    """审稿报告 JSON（data/outline/review_report.json）。"""
    report_path = api.ROOT / "data" / "outline" / "review_report.json"
    if not report_path.exists():
        return 404, {"error": "no report yet"}
    try:
        return 200, api.json.loads(report_path.read_text(encoding="utf-8"))
    except Exception as e:                                  # noqa: BLE001
        return 500, {"error": str(e)}


def handle_review_decisions(h):
    """用户对审稿发现的决策（accept/ignore）。

    文件不存在时返回**空决策列表 + 200**，而不是 404：
    “还没做决策”是正常初态，前端不该在控制台刷 404。
    """
    dec_path = api.ROOT / "data" / "outline" / "review_report.decisions.json"
    if not dec_path.exists():
        # `mtime: None` 不是摆设：前端保存时把它带回来，服务端据此判"这份决策
        # 是不是在别人写过之后又覆了上去"。文件不存在 = 谁都没写过，两边同值。
        return 200, {"decisions": [], "mtime": None}
    try:
        data = api.json.loads(dec_path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            # 不改 decisions 字段的形状（前端按它回填勾选），只多一个指纹。
            data["mtime"] = dec_path.stat().st_mtime
        return 200, data
    except Exception as e:                                  # noqa: BLE001
        return 500, {"error": str(e)}


def handle_prompts_list(h):
    """提示词模板列表（prompts/ 白名单内）。"""
    try:
        items = api.list_prompts()
        return 200, {"items": items, "count": len(items),
                     "dir": "prompts", "history_dir": "prompts/history"}
    except Exception as e:                                  # noqa: BLE001
        return 500, {"error": type(e).__name__ + ": " + str(e)[:200]}


def handle_prompts_get(h):
    """读取单个模板：`/prompts/get?name=x` 或 `/prompts/get/x` 两种写法都收。

    返回 `backups` 列表（最近 8 个）——用户在 GUI 里改坏模板后要能一键回退，
    所以备份列表必须在**读取**时一并给出，不能等写的时候才告诉他有备份。
    """
    q = h._query()
    p = _p(h)
    name = ((q.get("name") or [""])[0] if p == "/prompts/get"
            else p[len("/prompts/get/"):])
    path = api.prompt_path(name)
    if not path:
        return 404, {"error": "模板不存在或不在白名单: " + str(name)
                              + "（须匹配 prompts/stage[1-7]_*.md，禁止子目录与 ../）"}
    try:
        content = path.read_text(encoding="utf-8")
        st = path.stat()
        return 200, {
            "name": path.name,
            "content": content,
            "size": st.st_size,
            "modified": api.time.strftime("%Y-%m-%d %H:%M:%S",
                                          api.time.localtime(st.st_mtime)),
            "backups": [b.name for b in api.list_prompt_backups(path.name)[-8:]],
        }
    except Exception as e:                                  # noqa: BLE001
        return 500, {"error": type(e).__name__ + ": " + str(e)[:200]}


def handle_prompts_restore(h, body):
    """把一个历史备份恢复成当前模板：`{name, backup}`。

    ## 为什么必须走端点、不能让用户拿文件管理器覆盖

    `save_prompt` 每次写入都会把**当前版本**再备份一次。用户手工覆盖的话，
    那份"改坏的版本"**不会进备份链** —— 出问题后连对照物都没有，也就无从判断
    到底改动了什么。本端点复用 `save_prompt`，备份链保持连续：
    回滚动作本身也留痕（旧版仍可在 history/ 里找到）。

    参数 `backup` 必须是**该模板自己的**备份文件名（从 `/prompts/get` 的
    `backups` 字段拿），防止借这个端点读任意文件。
    """
    import nf_api as api

    name = api.prompt_name_ok(str(body.get("name") or "").strip())
    if not name:
        return 400, {"ok": False,
                     "error": "模板名不在白名单（须匹配 prompts/stage[1-7]_*.md）"}
    backup = str(body.get("backup") or "").strip()
    if not backup:
        return 400, {"ok": False, "error": "backup 必填（见 /prompts/get 的 backups 字段）"}

    allowed = {b.name for b in api.list_prompt_backups(name)}
    if backup not in allowed:
        return 400, {"ok": False,
                     "error": "备份不存在或不属于该模板: " + backup,
                     "available": sorted(allowed)[-8:]}
    bak_path = api.PROMPTS_HISTORY_DIR / backup
    try:
        content = api.nf_read_text(bak_path)
    except Exception as e:                                  # noqa: BLE001
        return 500, {"ok": False, "error": "读取备份失败: " + str(e)[:120]}

    ok, msg = api.save_prompt(name, content)
    if not ok:
        return 400, {"ok": False, "error": msg}
    return 200, {"ok": True, "name": name, "restored_from": backup,
                 "message": "已回滚 " + name + " ← " + backup
                            + "（回滚前的版本也已存入 prompts/history/，可再回退）",
                 "detail": msg}


def _factory_dir():
    """出厂副本目录（`prompts/factory/`）。

    与 `api.PROMPTS_DIR` 同根：工厂默认随包发布，用户日常保存**不碰**它。
    内容由 `scripts/prompt_factory.py --sync --yes` 在发版时固化 —— 这里只读。
    """
    return api.PROMPTS_DIR / "factory"


def _factory_diff(name):
    """当前模板与出厂版的差异（行数口径，给人看的）。缺任一侧返回 None。"""
    cur = api.PROMPTS_DIR / name
    fac = _factory_dir() / name
    if not cur.is_file() or not fac.is_file():
        return None
    try:
        c = api.nf_read_text(cur).splitlines()
        f = api.nf_read_text(fac).splitlines()
    except Exception:                                       # noqa: BLE001
        return None
    return {"current_lines": len(c), "factory_lines": len(f),
            "identical": c == f}


def handle_prompts_factory_restore(h, body):
    """把模板还原成**出厂默认**：`{name}`。

    ## 为什么单开一个端点，不复用 /prompts/restore

    `/prompts/restore` 的 `backup` 只能取 `prompts/history/` 里的文件名 ——
    而 history 是**用户的改动记录**，不是出厂版（详见 scripts/prompt_factory.py
    模块头：滚动淘汰 / 手改不留痕 / 升级覆盖，三种情况下 history 里都没有出厂版）。

    本端点读 `prompts/factory/`（只由发版流程写入），仍走 `api.save_prompt` 落盘
    —— 于是“还原”这个动作本身也进备份链：还原前的（改坏的）版本可以在 history
    里找到，判断"到底改坏了什么"时有对照物。
    """
    name = api.prompt_name_ok(str(body.get("name") or "").strip())
    if not name:
        return 400, {"ok": False,
                     "error": "模板名不在白名单（须匹配 prompts/stage[1-7]_*.md）"}
    fac = _factory_dir() / name
    if not fac.is_file():
        return 404, {"ok": False, "name": name,
                     "error": "该模板没有出厂副本：" + name,
                     "hint": ("出厂副本由发版流程固化（scripts/prompt_factory.py "
                              "--sync --yes）；这只说明随包版本里缺这一份，"
                              "不代表你的模板坏了。")}
    try:
        content = api.nf_read_text(fac)
    except Exception as e:                                  # noqa: BLE001
        return 500, {"ok": False, "error": "读取出厂副本失败: " + str(e)[:120]}
    diff = _factory_diff(name)
    ok, msg = api.save_prompt(name, content)
    if not ok:
        return 400, {"ok": False, "error": msg}
    return 200, {"ok": True, "name": name, "restored_from": "factory",
                 "diff": diff,
                 "message": "已还原 " + name + " 为出厂默认"
                            "（还原前的版本已存入 prompts/history/，可再退回）",
                 "detail": msg}


def handle_prompts_factory_info(h):
    """出厂副本盘点：哪些模板有出厂版、与当前是否一致。

    给界面用 —— 用户要能看见“保底在不在”，而不是点到按钮才发现没有。
    """
    fac_dir = _factory_dir()
    items = []
    for p in sorted(api.PROMPTS_DIR.glob("*.md")):
        if not api.PROMPT_NAME_RE.match(p.name):
            continue
        items.append({"name": p.name,
                      "has_factory": (fac_dir / p.name).is_file(),
                      "diff": _factory_diff(p.name)})
    return 200, {"ok": True, "dir": "prompts/factory",
                 "factory_exists": fac_dir.is_dir(),
                 "items": items,
                 "missing": [i["name"] for i in items if not i["has_factory"]]}


def handle_proofread_report(h):
    """校对报告（stage 5.5）。

    schema 与 review_report 对齐（含 `suggested_action`），
    故 GUI 可直接复用审稿界面组件与决策链路。
    """
    pp = api.ROOT / "data" / "outline" / "proofread_report.json"
    if not pp.exists():
        return 404, {"error": "暂无校对报告",
                     "hint": "先运行校对：POST /proofread/run，"
                             "或 python scripts/proofread.py"}
    try:
        return 200, api.json.loads(api.nf_read_text(pp))
    except Exception as e:                                  # noqa: BLE001
        return 500, {"error": type(e).__name__ + ": " + str(e)[:200]}


def handle_estimate(h):
    """生成前 token / 费用预估（确定性，零 LLM 调用）。

    ?stage=4 只估阶段4；?stages=1,2,3 估指定阶段；?no_history=1 强制字符折算。
    三种取参口径的优先级：`stage` > `stages`。
    """
    try:
        q = h._query()
        stage_raw = (q.get("stage") or [""])[0].strip()
        stages_raw = (q.get("stages") or [""])[0].strip()
        stages = None
        if stage_raw:
            stages = [int(stage_raw)]
        elif stages_raw:
            stages = [int(x) for x in stages_raw.split(",") if x.strip().isdigit()]
        no_hist = (q.get("no_history") or ["0"])[0].lower() in ("1", "true", "yes")
        return 200, api.estimate_mod.estimate(stages, use_history=not no_hist)
    except Exception as e:                                  # noqa: BLE001
        return 500, {"error": type(e).__name__ + ": " + str(e)[:200]}


def handle_book_pacing(h):
    """章节节奏。

    `?source=current` 实时算本书（读 data/chapters/*）；
    缺省读拆书产物 data/state/book_pacing.json。
    """
    try:
        q = h._query()
        src = (q.get("source") or [""])[0].strip()
        if src == "current":
            scope = (q.get("scope") or [""])[0].strip() or None
            return 200, api.book_split_mod.analyze_project_chapters(scope)
        bp = api.ROOT / "data" / "state" / "book_pacing.json"
        if not bp.exists():
            return 404, {"ok": False, "error": "尚无拆书结果",
                         "hint": "POST /book/split {path} 导入参考书，"
                                 "或用 /book/pacing?source=current 看本书节奏"}
        return 200, api.json.loads(api.nf_read_text(bp))
    except Exception as e:                                  # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_homogeneity(h):
    """同质化/退化报告（P1，零 token 只读）。

    `GET /homogeneity`               → 汇总（每章字数、findings、跳过原因）
    `GET /homogeneity?chapter=3`     → 第 3 章完整报告（含 metrics 与逐条 detail）

    **不重算**：只读 stage4/stage6 落盘的 JSON。重算会把"落盘那一刻"的结论
    换成"现在这版正文"的结论，而诊断的价值就在于它记的是当时那一版。
    """
    from utils import homogeneity as homo
    try:
        q = h._query()
        chapter = (q.get("chapter") or [""])[0].strip()
        if chapter:
            rep = homo.load_report(api.ROOT, chapter)
            if rep is None:
                return 404, {
                    "ok": False,
                    "error": "没有第 %s 章的同质化报告" % chapter,
                    "hint": "跑过 stage4（初稿）或 stage6（润色）之后才有；"
                            "也可单独测: python scripts/utils/homogeneity.py <章节.md>",
                }
            return 200, {"ok": True, "chapter": chapter, "report": rep}
        data = homo.collect_reports(api.ROOT)
        return 200, dict({"ok": True}, **data)
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_review_ledger(h):
    """七维评审账本（2026-10-20，零 token 只读）。

    `GET /review/ledger`           → 汇总 + 逐章一行（均分/完整与否/未举证维度）
    `GET /review/ledger?chapter=3` → 单章七维明细（含举证原句与未举证原因）

    数据来源是 stage5 落盘的 `data/review/`（`utils.review_ledger`），
    本端点**只读不重算** —— 重算是模型行为，不该由看板触发。
    """
    from utils import review_ledger as rl
    base = Path(api.ROOT) / "data" / "review"
    try:
        q = h._query()
        chapter = (q.get("chapter") or [""])[0].strip()
        if chapter:
            try:
                n = int(chapter)
            except ValueError:
                return 400, {"ok": False, "error": "chapter 必须是整数"}
            p = base / ("%02d.json" % n)
            if not p.exists():
                return 404, {"ok": False, "error": "第 %d 章还没有七维评审" % n}
            return 200, dict({"ok": True}, **json.loads(p.read_text(encoding="utf-8")))
        rows = []
        for p in sorted(base.glob("*.json")):
            if p.name == "summary.json":
                continue
            try:
                d = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            rows.append({
                "chapter": d.get("chapter"),
                "mean": d.get("mean"),
                # 审美五问（2026-10-20）：独立字段，老账本没有 → None
                "aesthetic_mean": (d.get("aesthetic") or {}).get("mean"),
                "aesthetic_complete": bool(d.get("aesthetic_complete")),
                "complete": bool(d.get("complete")),
                "verified_count": d.get("verified_count"),
                "unverified": d.get("unverified") or [],
                "missing": d.get("missing") or [],
                "scores": {k: v.get("score") for k, v in (d.get("dims") or {}).items()},
            })
        summary = {}
        sp = base / "summary.json"
        if sp.exists():
            try:
                summary = json.loads(sp.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                summary = {}
        return 200, {
            "ok": True,
            "dimensions": [{"code": d["code"], "label": d["label"]} for d in rl.DIMENSIONS],
            "aesthetic_questions": [{"code": q["code"], "label": q["label"]} for q in rl.AESTHETIC],
            "summary": summary,
            "chapters": rows,
            "exists": bool(rows),
        }
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_review_structure(h):
    """结构指标（文学质量抽样提示，2026-11-05，零 token 只读）。

    `GET /review/structure` → 六项结构指标 + 每章是否“需人工抽样”

    数据由 stage5 落盘（`utils.judge.structure` → `data/review/structure.json`），
    本端点**只读不重算** —— 与 `/review/ledger` 同一条纪律：看板不制造结论。
    阈值在 `data/judge/caliber.json`（J16–J21），缺判据时如实返回 `missing_criteria`，
    不回落默认值。
    """
    base = Path(api.ROOT) / "data" / "review"
    p = base / "structure.json"
    try:
        if not p.exists():
            return 200, {"ok": True, "exists": False,
                         "hint": "还没算过结构指标 —— 跑一次阶段 5（逻辑检查）之后自动生成；"
                                 "或 python scripts/judge_structure.py 单独跑"}
        data = json.loads(p.read_text(encoding="utf-8"))
        return 200, dict({"ok": True, "exists": True}, **data)
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_review_structure_locate(h):
    """结构指标**定位到段**（2026-12-07，零 token 只读）。

    `GET /review/structure/locate?chapter=3`

    与 `/review/structure` 的区别：那个只说“这一章越线了”，这个回答“先是哪几段”。
    **不读缓存、每次重算** —— 作者可能刚手改过稿，缓存会给出旧答案
    （与 `/review/three_state` 同一条纪律）。

    纪律：只给证据，不给结论。不返回“这段该删”，只返回“这段贡献了多少”。
    """
    from utils.judge import structure as st
    from utils.judge.locate import locate_chapter
    try:
        q = h._query()
        want = (q.get("chapter") or [""])[0].strip()
        try:
            n = int(want) if want else None
        except ValueError:
            return 400, {"ok": False, "error": "chapter 必须是章号（整数）"}
        res = st.collect(Path(api.ROOT), limit=[n] if n else None)
        if not res.get("ok"):
            return 200, {"ok": True, "exists": False,
                         "hint": res.get("error") or "结构指标算不了"}
        cdir = Path(api.ROOT) / "data" / "chapters" / "raw"
        chapters = []
        for c in res.get("chapters") or []:
            p = cdir / ("%02d.md" % c["chapter"])
            if not p.is_file() or not c.get("triggered"):
                chapters.append({"chapter": c["chapter"], "located": [],
                                 "reason": ("这一章没有越线项" if c.get("triggered") == []
                                            else "找不到正文 data/chapters/raw/%02d.md" % c["chapter"])})
                continue
            text = p.read_text(encoding="utf-8", errors="replace")
            chapters.append({"chapter": c["chapter"],
                             "metrics": c["metrics"],
                             "located": locate_chapter(text, c["triggered"])})
        if not chapters:
            return 200, {"ok": True, "exists": False,
                         "hint": "盘上没有正文（data/chapters/raw 是空的）"}
        return 200, {"ok": True, "exists": True,
                     "caliber_version": res.get("caliber_version"),
                     "missing_criteria": res.get("missing_criteria") or [],
                     "chapters": chapters,
                     "note": "只把越线项拆到段级；改不改、怎么改是作者的判断"}
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_review_structure_compare(h, body):
    """同一章改前/改后对照（2026-12-07，零 token，只读工作区内的稿）。

    `POST /review/structure/compare {before, after}` —— 两个相对路径（工作区内）。
    回答的是**闭环**问题：“这次改动到底改好了没有”，而不是“有没有越线”。

    为什么是 POST：要传两个正文内容，放 query 里会超长且难编码。
    它**不写盘、不调模型** —— 与 `rewrite-audit` 同族（只读工具）。
    """
    from utils.judge import structure as st
    from utils.judge.locate import summary as cmp_summary
    body = body or {}
    root = Path(api.ROOT).resolve()
    texts = {}
    for key in ("before", "after"):
        rel = str(body.get(key) or "").strip()
        if not rel:
            return 400, {"ok": False, "error": "%s 必填（工作区内的 .md/.txt 路径）" % key}
        p = (root / rel).resolve()
        # 越界检查：与 `/rewrite/audit` 同一条红线（只读工作区内）
        if root not in p.parents and p != root:
            return 400, {"ok": False, "error": "%s 必须在工作区内：%s" % (key, rel)}
        if not p.is_file():
            return 400, {"ok": False, "error": "%s 找不到：%s" % (key, rel)}
        texts[key] = p.read_text(encoding="utf-8", errors="replace")
    try:
        mb = st.measure(texts["before"])
        ma = st.measure(texts["after"])
        out = cmp_summary(mb, ma)
        return 200, {"ok": True, "before": mb, "after": ma, **out}
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_three_state(h):
    """三份稿对照（零 token，只读盘）：原稿 → 检查稿 → 润色稿，哪一段在哪一步被删。

    `GET /review/three_state`           → 全书汇总 + 逐章被删段落
    `GET /review/three_state?chapter=3` → 只给第 3 章

    纪律（与 `three_state_diff` 同源，别在这里另写一套判据）：**只给证据，不给结论**。
    线索只到“对白 / 长旁白 / 与上一段接近重复 / 未分类”；离题与设定冲突要读全书，本端点不猜。
    重算而不读缓存：三份稿就是盘上事实，缓存反而会在作者手改后给出旧答案。
    """
    import three_state_diff as tsd
    try:
        q = h._query()
        want = (q.get("chapter") or [""])[0].strip()
        rep = tsd.run(Path(api.ROOT))
        if not rep["chapters"]:
            return 200, {"ok": True, "exists": False,
                         "hint": "盘上还没有可对照的稿子 —— 需要原稿、检查稿、润色稿里"
                                 "至少两层有同一章。跑完阶段 4 / 5 / 6 之后就有了。"}
        chapters = rep["chapters"]
        if want:
            try:
                n = int(want)
            except ValueError:
                return 400, {"ok": False, "error": "chapter 必须是整数"}
            chapters = [c for c in chapters if c["chapter"] == n]
            if not chapters:
                return 404, {"ok": False, "error": "第 %d 章没有可对照的层" % n}
        return 200, {"ok": True, "exists": True, "summary": rep["summary"],
                     "chapters": chapters}
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_chapter_function(h):
    """GET /review/chapter_function[?chapter=N] → 章职能核查（零 token 只读）。

    查“这一章有没有兑现章大纲写的事”：涉及角色 / 场景是强判据（大纲点名、正文没有 → 报），
    核心事件 / 小目标 / 悬念钩子只比已知专名与编号（没出现不代表没写）。
    **不给分**，只给核查表与“需你过目”的条目。
    """
    from utils import chapter_function as cfn
    try:
        q = h._query()
        one = (q.get("chapter") or [""])[0].strip()
        if one:
            try:
                n = int(one)
            except ValueError:
                return 400, {"ok": False, "error": "chapter 必须是整数"}
            return 200, dict({"ok": True}, **cfn.check_chapter(n, api.ROOT))
        return 200, cfn.check_book(api.ROOT)
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_chapter_function_report(h, body):
    """POST /review/chapter_function/report → 把核查表落成 md + json（零 token）。"""
    from utils import chapter_function as cfn
    try:
        rep = cfn.check_book(api.ROOT)
        p = cfn.write_report(rep, api.ROOT)
        return 200, {"ok": True, "path": str(p), "stats": rep.get("stats")}
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_review_unreadable(h):
    """读不通的句子（零 token，只读盘）：句法层的结构缺件。

    `GET /review/unreadable`           → 全书逐章
    `GET /review/unreadable?chapter=3` → 只给第 3 章

    与 `/review/three_state` 的分工：那份说“哪一步删了什么”，这份说“留下的句子里，
    哪些没头没尾”。取正文按 refined > checked > raw（与病灶词扫描同一判据）。
    **只报结构缺件**（碎句 / 引介语后面没有主句）；语义讲不通的句子机器判不了，
    这一点写在返回的 `boundary` 里，免得作者以为“没报就是读得通”。
    """
    from utils import ai_voice
    try:
        q = h._query()
        ch = (q.get("chapter") or [""])[0].strip()
        n = None
        if ch:
            try:
                n = int(ch)
            except ValueError:
                return 400, {"ok": False, "error": "chapter 必须是整数"}
        rep = ai_voice.scan_book(Path(api.ROOT), n)
        rep["boundary"] = "只抓结构缺件（没头没尾、半句话）。语义上讲不通的句子要读懂上下文，机器判不了。"
        return 200, rep
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_story_state(h):
    """一致性账本（P3，零 token 只读）。

    `GET /story_state`          → 摘要 + 全部冲突
    `GET /story_state?chapter=3`→ 只取第 3 章

    账本由 stage4 逐章增量更新（`utils.story_state.update_chapter`），
    本端点**只读不重算** —— 重算会覆盖掉"写到那一章时"的判定。
    """
    from utils import story_state as ss
    try:
        q = h._query()
        chapter = (q.get("chapter") or [""])[0].strip()
        state = ss.load_state(api.ROOT)
        conflicts = state.get("conflicts") or []
        reviewed = ss.annotate_review(api.ROOT, state)
        pending_review = [e for e in (reviewed.get("events") or [])
                          if e.get("needs_review") is True]
        if chapter:
            try:
                n = int(chapter)
            except ValueError:
                return 400, {"ok": False, "error": "chapter 必须是整数"}
            mine = [c for c in conflicts if c.get("chapter") == n]
            return 200, {"ok": True, "chapter": n, "summary": ss.summarize(state),
                         "conflicts": mine,
                         "needs_review": len([e for e in pending_review
                                              if e.get("chapter") == n])}
        return 200, {
            "ok": True,
            "summary": ss.summarize(state),
            "events": len(state.get("events") or []),
            "updated_at": state.get("updated_at"),
            "conflicts": conflicts,
            "needs_review": len(pending_review),
            "needs_review_chapters": sorted({
                e.get("chapter") for e in pending_review
                if isinstance(e.get("chapter"), int)}),
        }
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_consistency_report(h):
    """一致性检查（2026-12-22，只读、零 token）：`GET /consistency/report`。

    每次现算（与原型 1 秒级性能同量级），不落报告文件；结果只报不拦。
    对比起点（`data/state/consistency_baseline.json`）存在时一并返回新增/已解决/未变；
    每章写完后自动复查留下的最近快照作为 `latest_snapshot` 一并带回（只读展示）。
    """
    from utils import consistency_lint as cl
    try:
        data = cl.run(api.ROOT)
        data["latest_snapshot"] = cl.load_snapshot(api.ROOT)
        return 200, dict({"ok": True}, **data)
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_consistency_baseline(h, body):
    """存对比起点：`POST /consistency/baseline`。

    把当前这次检查结果存成 `data/state/consistency_baseline.json`（旧文件先备份进
    `data/state/history/`）。只写这一个状态文件，不改正文/设定/进度；与 `/handoff/export`
    同族，Agent 也可调用。
    """
    from utils import consistency_lint as cl
    try:
        saved = cl.save_baseline(api.ROOT)
        data = cl.run(api.ROOT)
        return 200, {
            "ok": True,
            "saved": {
                "saved_at": saved.get("saved_at"),
                "chapter_count": saved.get("chapter_count"),
                "findings": len(saved.get("findings") or []),
            },
            "baseline_diff": data.get("baseline_diff"),
        }
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_decompose_consent(h):
    """拆解功能的声明状态（GET）。没同意时前端必须挡住入口。"""
    from utils import style_profile as sp
    try:
        return 200, dict({"ok": True}, **sp.consent_state(api.ROOT))
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_decompose_snippets(h):
    """已保存的参考片段（GET）。"""
    from utils import style_profile as sp
    try:
        data = sp.load_snippets(api.ROOT)
        return 200, {"ok": True, "saved": data}
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_decompose_candidates(h, body):
    """抽取候选片段（只读、**不落盘**）。

    为什么候选不落盘：一旦写进工作区，它就会跟着快照、归档、打包走 ——
    那是"复制"不是"参考"。用户勾选之后才由 /decompose/snippets/save 写入。
    """
    from utils import style_profile as sp
    try:
        p = str(body.get("path") or "").strip()
        if not p:
            return 400, {"ok": False, "error": "path 必填（要拆解的文件）"}
        path = Path(p)
        if not path.is_file():
            return 404, {"ok": False, "error": "文件不存在: %s" % p}
        if path.stat().st_size > 5 * 1024 * 1024:
            return 400, {"ok": False, "error": "文件超过 5MB，请先分卷"}
        # 按后缀抽纯文本（.txt/.md/.docx/.pdf）—— 2026-11-04：此前一律 read_text，
        # 作者交 .docx/.pdf 时读进来是二进制，候选片段必然为空（“提取候选片段失败”）。
        ok_src, text, err_src = sp.read_source_text(path)
        if not ok_src:
            return 400, {"ok": False, "error": err_src}
        try:
            per_kind = max(1, min(int(body.get("per_kind") or 2), 3))
        except (TypeError, ValueError):
            per_kind = 2
        picks = sp.extract_snippets(text, per_kind=per_kind)
        return 200, {
            "ok": True,
            "candidates": picks,
            "count": len(picks),
            "saved_default": [],
            "note": "候选只在内存，未写入磁盘；勾选后才会保存（默认一条都不选）",
        }
    except Exception as e:                                     # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_write_log(h):
    """`GET /chapters/write_log?n=3&limit=50` —— 这一章的改动流水（新 → 旧）。

    只读、零 token。数据是 `data/state/write_log.jsonl`（`utils.write_log` 追加）。
    “这一段怎么变成这样了”问的就是它：什么时候、哪条通道（手改 / 采用候选 / 回退）、
    字数怎么变。**不返回正文**（正文真源只有 data/chapters/ 一份）。
    """
    q = h._query()
    raw_n = (q.get("n") or q.get("chapter") or [""])[0]
    chapter = int(raw_n) if str(raw_n).strip().isdigit() else None
    try:
        limit = int((q.get("limit") or ["50"])[0])
    except (TypeError, ValueError):
        limit = 50
    limit = max(1, min(limit, 500))
    from utils import write_log
    rows = write_log.recent(chapter=chapter, limit=limit, root=api.ROOT)
    return 200, {"ok": True, "n": chapter, "count": len(rows), "entries": rows}


def handle_chapters_history(h):
    """章节历史版本：?n=3 → 第 3 章的备份列表（新 → 旧）。

    章节号必填且必须可解析为整数——`_pick_chapter_path()` 需要明确的 n，
    没有“默认章节”这种合理语义。
    """
    try:
        q = h._query()
        raw_n = (q.get("n") or q.get("chapter") or [""])[0]
        if not str(raw_n).strip().isdigit():
            return 400, {"ok": False, "error": "n 必填且为章节号（如 ?n=3）"}
        n = int(raw_n)
        versions = api.refine_ch_mod.list_versions(n, root=api.ROOT)
        target = api.refine_ch_mod._pick_chapter_path(n, root=api.ROOT)
        return 200, {
            "ok": True, "n": n,
            "current": str(target) if target else None,
            "history_dir": str(api.refine_ch_mod._history_dir(api.ROOT)),
            "count": len(versions),
            "versions": versions,
        }
    except Exception as e:                                  # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


# 本模块负责的端点（供自检与文档）
# ---------------------------------------------------------------- 残稿（2026-10-20）
# 路径一律用 api.ROOT 绝对拼接：打包态的 CWD 不是工作区，相对路径会读错目录。
def _trunc_store():
    from utils import truncated_store as ts
    ts.TRUNC_DIR = Path(api.ROOT) / "data" / "state" / "truncated"
    ts.RAW_DIR = Path(api.ROOT) / "data" / "chapters" / "raw"
    return ts


def handle_truncated(h):
    """残稿清单（零 token 只读）。

    为什么要有：截断时我们**不落盘**（纪律正确），但人看不见那份 3000 字的开头，
    只看到“失败”。书童把这类叫“失败恢复候选”，这里给同一件事一个可见入口。
    """
    try:
        ts = _trunc_store()
        items = ts.list_items()
        return 200, {"ok": True, "items": items, "count": len(items),
                     "adopted": {str(k): v for k, v in ts.adopted_marks().items()},
                     "min_chars": ts.MIN_ADOPT_CHARS,
                     "dir": "data/state/truncated"}
    except Exception as e:                                  # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_truncated_read(h):
    """读一份残稿全文：`GET /truncated/item?name=xxx.txt`（只允许 basename）。"""
    try:
        q = h._query()
        name = (q.get("name") or [""])[0]
        ts = _trunc_store()
        return 200, {"ok": True, "name": Path(name).name, "text": ts.read_item(name)}
    except FileNotFoundError as e:
        return 404, {"ok": False, "error": str(e)}
    except Exception as e:                                  # noqa: BLE001
        return 400, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_gate_artifacts(h):
    """审批门产物概况（零 token 只读）：`GET /gate/artifacts?stage=N`。

    为什么要有：收件箱每个门要显示“这个阶段到底产出了什么”。stage 1/2/6 的产物
    是文件，前端 readPreview 还能数行；stage 3/4/7 的产物是**目录**，前端数不出来 ——
    于是收件箱那一行“产物概况”永远空白（2026-10-24 用户复现：“产物概况依旧是空
    的，不显示东西”）。行数/章节数/字数在后端按确定性规则数（utils.stage_artifacts
    单源），这里只做接线。
    """
    try:
        raw = (h._query().get("stage") or [""])[0]
        if not str(raw).isdigit() or not (1 <= int(raw) <= 8):
            return 400, {"ok": False, "error": "stage 须为 1-8"}
        stage = int(raw)
        from utils.stage_artifacts import summarize_artifacts
        items = summarize_artifacts(stage, api.ROOT)
        return 200, {"ok": True, "stage": stage, "artifacts": items}
    except Exception as e:                                  # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_truncated_adopt(h, body):
    """采纳为第 N 章草稿：`POST /truncated/adopt {name, chapter, replace?}`。

    采纳**不等于完成**：写进 raw 的同时打侧车标记，`is_chapter_complete` 见到标记
    仍判未完成（残稿就是残稿）。补齐后由用户点“已补齐”清标记。
    """
    try:
        ts = _trunc_store()
        ok, msg = ts.adopt((body or {}).get("name"), (body or {}).get("chapter"),
                           replace=bool((body or {}).get("replace")))
        return (200 if ok else 400), ({"ok": True, "message": msg} if ok
                                      else {"ok": False, "error": msg})
    except Exception as e:                                  # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_truncated_clear(h, body):
    """“已补齐”：清掉某章的自残稿标记，恢复正常完成判定。"""
    try:
        ts = _trunc_store()
        ok = ts.clear_mark((body or {}).get("chapter"))
        return (200 if ok else 404), (
            {"ok": True, "message": "已清除第 %s 章的残稿标记" % (body or {}).get("chapter")}
            if ok else {"ok": False, "error": "该章没有残稿标记"})
    except Exception as e:                                  # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


# ---------------------------------------------------------------- 伏笔台账（2026-10-20）
def _foreshadow_mod():
    from utils import foreshadow as fs
    fs.OUTLINE_DIR = Path(api.ROOT) / "data" / "outline" / "chapters"
    fs.GLOBAL_OUTLINE = Path(api.ROOT) / "data" / "outline" / "global.md"
    fs.STATUS_PATH = Path(api.ROOT) / "data" / "state" / "foreshadow_status.json"
    return fs


def _foreshadow_stale_after():
    """阈值取 gates.foreshadow_stale（默认 30 章）；读不到就用默认。"""
    try:
        cfg = api.load_all()[0]
        v = ((cfg or {}).get("gates") or {}).get("foreshadow_stale")
        return int(v) if v is not None else None
    except Exception:                                       # noqa: BLE001
        return None


def _latest_chapter_no():
    """最新章节号（raw / checked / refined 里最大的）。台账用它算“闲置几章”。"""
    best = 0
    for sub in ("refined", "checked", "raw"):
        d = Path(api.ROOT) / "data" / "chapters" / sub
        if not d.exists():
            continue
        for f in d.glob("*.md"):
            try:
                best = max(best, int(f.stem))
            except (TypeError, ValueError):
                continue
    return best or None


def handle_foreshadow(h):
    """伏笔台账（零 token 只读）：`GET /foreshadow`。

    数据来源只有两个确定性入口：章大纲的“悬念钩子”+ 后续章的文本重合。
    **回收不自动判定** —— 文本相似不等于解决了，自动判会让台账变谎话。
    """
    try:
        fs = _foreshadow_mod()
        data = fs.collect(stale_after=_foreshadow_stale_after(),
                          latest_chapter=_latest_chapter_no())
        return 200, {"ok": True, **data, "markdown": fs.render_markdown(data)}
    except Exception as e:                                  # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_foreshadow_status(h, body):
    """人工拍板：`POST /foreshadow/status {id, status, reason}`。

    closed / abandoned **必须写理由**：这是唯一能防止台账被随手清空的东西。
    人工标记压过自动判定（与素材裁决同口径）。
    """
    try:
        fs = _foreshadow_mod()
        ok, msg = fs.set_status((body or {}).get("id"), (body or {}).get("status"),
                                (body or {}).get("reason") or "",
                                stale_after=_foreshadow_stale_after(),
                                latest_chapter=_latest_chapter_no())
        return (200 if ok else 400), ({"ok": True, "message": msg} if ok
                                      else {"ok": False, "error": msg})
    except Exception as e:                                  # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_foreshadow_evidence(h, body):
    """记埋点原句：`POST /foreshadow/evidence {id, evidence, planted_chapter?}`。

    一致性检查拿它回埋点章逐字核对；没有原句的条目保持“未核对”，不冒充已核对。
    """
    try:
        fs = _foreshadow_mod()
        b = body or {}
        planted = b.get("planted_chapter", b.get("plantedChapter"))
        ok, msg = fs.set_evidence(
            b.get("id"), b.get("evidence") or "", planted,
            stale_after=_foreshadow_stale_after(),
            latest_chapter=_latest_chapter_no())
        return (200 if ok else 400), ({"ok": True, "message": msg} if ok
                                      else {"ok": False, "error": msg})
    except Exception as e:                                  # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_foreshadow_evidence_void(h, body):
    """作废已锚定的埋点原句：`POST /foreshadow/evidence/void {id, reason}`。

    只写 `evidence_void`（原因 + 时间），不改 `evidence`/`evidence_anchor`。
    """
    try:
        fs = _foreshadow_mod()
        b = body or {}
        ok, msg = fs.void_evidence(
            b.get("id"), b.get("reason") or "",
            stale_after=_foreshadow_stale_after(),
            latest_chapter=_latest_chapter_no())
        return (200 if ok else 400), ({"ok": True, "message": msg} if ok
                                      else {"ok": False, "error": msg})
    except Exception as e:                                  # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


# ---------------------------------------------------------------- 伏笔账本（卡 2，2026-12-22）
def _foreshadow_ledger_mod():
    from utils import foreshadow_ledger as fl
    return fl


def _foreshadow_ledger_root():
    return Path(api.ROOT)


def _ledger_record_or_none(fl, root, record_id):
    try:
        return fl.get_record(root, record_id)
    except Exception:                                      # noqa: BLE001
        return None


def handle_foreshadow_ledger(h):
    """只读伏笔账本：`GET /foreshadow/ledger`（?id= 取单条，?status= 过滤）。"""
    from utils import foreshadow_ledger as fl
    try:
        root = _foreshadow_ledger_root()
        q = h._query() if hasattr(h, "_query") else {}
        rid = (q.get("id") or [""])[0]
        status = (q.get("status") or [""])[0]
        if rid:
            rec = fl.get_record(root, rid)
            if rec is None:
                return 404, {"ok": False, "error": "没有这条伏笔：%s" % rid}
            return 200, {"ok": True, "record": rec}
        data = fl.list_ledger(root, status=status or None)
        return 200, {"ok": True, **data}
    except fl.LedgerError as e:
        return 400, {"ok": False, "error": str(e)}
    except Exception as e:                                  # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_foreshadow_ledger_create(h, body):
    """新建伏笔（初始已计划）：`POST /foreshadow/ledger/create`。"""
    try:
        fl = _foreshadow_ledger_mod()
        b = body or {}
        ok, res = fl.create_record(
            _foreshadow_ledger_root(),
            title=b.get("title"), content=b.get("content"),
            target_effect=b.get("target_effect") or "",
            planting_position=b.get("planting_position"),
            resolution_position=b.get("resolution_position"),
            record_id=b.get("id") or b.get("record_id"))
        if not ok:
            return 400, {"ok": False, "error": res}
        return 200, {"ok": True, "record": res,
                     "message": "已新建伏笔 %s（已计划）" % res.get("id")}
    except Exception as e:                                  # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_foreshadow_ledger_evidence(h, body):
    """给伏笔记埋设/收回证据：`POST /foreshadow/ledger/evidence`。"""
    try:
        fl = _foreshadow_ledger_mod()
        root = _foreshadow_ledger_root()
        b = body or {}
        ok, msg = fl.set_evidence(
            root, b.get("id"), b.get("kind", b.get("evidence_kind")),
            b.get("chapter"), b.get("quote"), start=b.get("start"),
            layer=b.get("layer") or "")
        if not ok:
            return 400, {"ok": False, "error": msg}
        return 200, {"ok": True, "message": msg,
                     "record": _ledger_record_or_none(fl, root, b.get("id"))}
    except Exception as e:                                  # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_foreshadow_ledger_evidence_void(h, body):
    """作废伏笔证据（必须写原因）：`POST /foreshadow/ledger/evidence/void`。"""
    try:
        fl = _foreshadow_ledger_mod()
        root = _foreshadow_ledger_root()
        b = body or {}
        ok, msg = fl.void_evidence(root, b.get("id"),
                                   b.get("kind", b.get("evidence_kind")),
                                   b.get("reason") or "")
        if not ok:
            return 400, {"ok": False, "error": msg}
        return 200, {"ok": True, "message": msg,
                     "record": _ledger_record_or_none(fl, root, b.get("id"))}
    except Exception as e:                                  # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_foreshadow_ledger_status(h, body):
    """按固定路线切换伏笔状态：`POST /foreshadow/ledger/status`。"""
    try:
        fl = _foreshadow_ledger_mod()
        root = _foreshadow_ledger_root()
        b = body or {}
        ok, msg = fl.set_status(root, b.get("id"), b.get("status"))
        if not ok:
            return 400, {"ok": False, "error": msg}
        return 200, {"ok": True, "message": msg,
                     "record": _ledger_record_or_none(fl, root, b.get("id"))}
    except Exception as e:                                  # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_foreshadow_ledger_scope(h, body):
    """标记/取消范围已写完：`POST /foreshadow/ledger/scope`。"""
    try:
        fl = _foreshadow_ledger_mod()
        root = _foreshadow_ledger_root()
        b = body or {}
        ok, msg = fl.mark_scope_written(
            root, b.get("scope"), b.get("scope_id") or b.get("id"),
            bool(b.get("written", True)))
        if not ok:
            return 400, {"ok": False, "error": msg}
        data = fl.list_ledger(root)
        return 200, {"ok": True, "message": msg,
                     "written_scopes": data.get("written_scopes", []),
                     "overdue_ids": data.get("overdue_ids", [])}
    except Exception as e:                                  # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


# ---------------------------------------------------------------- 交接稿（2026-10-20）
def handle_handoff_export(h, body):
    """导出交接稿：`POST /handoff/export {chapter?}` → `data/handoff/第N章后.md`。

    v0.10“可带走”：把“写到哪了 + 接下来写什么”压成一份可粘给任何模型的
    markdown。纯确定性拼装（零 token），只写导出物，不改书稿与进度 ——
    与 `/export/markdown` 同族，故 Agent 可调。
    """
    try:
        from utils import handoff as ho
        chapter = (body or {}).get("chapter")
        data = ho.export(chapter=int(chapter) if chapter is not None else None,
                         root=Path(api.ROOT))
        return 200, {"ok": True, "path": data["path"], "chapter": data["chapter"],
                     "next_chapter": data["next_chapter"],
                     "problems": data["problems"], "text": data["text"]}
    except Exception as e:                                  # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_handoff_index(h):
    """GET /handoff/index → 构建并返回 L1 接手索引（**不含正文**）。

    M8（2026-11-04 作者拍板）：新会话接手先读这一层——作品身份 + 章目录 +
    stage + 绑定，要正文再走 L2/L3（`chapter_handoff.get_l2/get_l3_full`）。
    索引写到 `<ROOT>/data/state/chapter_handoff.json`；每次调用重建，幂等。
    """
    try:
        import chapter_handoff as ch
        root = Path(api.ROOT)
        ch.build_index(root=root,
                       index_path=root / "data" / "state" / "chapter_handoff.json")
        l1 = ch.list_l1(root=root)
        return 200, {"ok": True, "total": l1.get("total", 0),
                     "generated_at": l1.get("generated_at", ""),
                     "work_identity": l1.get("work_identity", {}),
                     "chapters": l1.get("chapters", [])}
    except Exception as e:                                  # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


ROUTES = (
    ("GET", "/jobs/{id}", handle_jobs),
    ("GET", "/review/report", handle_review_report),
    ("GET", "/review/decisions", handle_review_decisions),
    ("GET", "/prompts/list", handle_prompts_list),
    ("GET", "/prompts/get", handle_prompts_get),
    ("POST", "/prompts/restore", handle_prompts_restore),
    ("GET", "/prompts/factory", handle_prompts_factory_info),
    ("POST", "/prompts/factory_restore", handle_prompts_factory_restore),
    ("GET", "/proofread/report", handle_proofread_report),
    ("GET", "/estimate", handle_estimate),
    ("GET", "/book/pacing", handle_book_pacing),
    ("GET", "/homogeneity", handle_homogeneity),
    ("GET", "/story_state", handle_story_state),
    # 一致性检查（2026-12-22）：同章重复句 / 名字变体 / 角色断线 / 出场矩阵 / 伏笔原文回验
    ("GET", "/consistency/report", handle_consistency_report),
    ("POST", "/consistency/baseline", handle_consistency_baseline),
    ("GET", "/review/ledger", handle_review_ledger),
    ("GET", "/review/structure", handle_review_structure),
    ("GET", "/review/structure/locate", handle_review_structure_locate),
    ("POST", "/review/structure/compare", handle_review_structure_compare),
    ("GET", "/review/three_state", handle_three_state),
    ("GET", "/review/unreadable", handle_review_unreadable),
    # 章职能核查（2026-11-14）：这一章有没有兑现章大纲写的事（零 token，不给分）。
    ("GET", "/review/chapter_function", handle_chapter_function),
    ("POST", "/review/chapter_function/report", handle_chapter_function_report),
    ("GET", "/decompose/consent", handle_decompose_consent),
    ("GET", "/decompose/snippets", handle_decompose_snippets),
    ("GET", "/chapters/history", handle_chapters_history),
    ("GET", "/chapters/write_log", handle_write_log),
    # 残稿可见可采纳（2026-10-20）
    ("GET", "/truncated", handle_truncated),
    ("GET", "/gate/artifacts", handle_gate_artifacts),
    ("GET", "/truncated/item", handle_truncated_read),
    ("POST", "/truncated/adopt", handle_truncated_adopt),
    ("POST", "/truncated/clear", handle_truncated_clear),
    # 伏笔台账（2026-10-20）
    ("GET", "/foreshadow", handle_foreshadow),
    ("POST", "/foreshadow/status", handle_foreshadow_status),
    ("POST", "/foreshadow/evidence", handle_foreshadow_evidence),
    ("POST", "/foreshadow/evidence/void", handle_foreshadow_evidence_void),
    # 伏笔账本（卡 2，2026-12-22）：状态机 + 锚定证据 + 超期清单
    ("GET", "/foreshadow/ledger", handle_foreshadow_ledger),
    ("POST", "/foreshadow/ledger/create", handle_foreshadow_ledger_create),
    ("POST", "/foreshadow/ledger/evidence", handle_foreshadow_ledger_evidence),
    ("POST", "/foreshadow/ledger/evidence/void", handle_foreshadow_ledger_evidence_void),
    ("POST", "/foreshadow/ledger/status", handle_foreshadow_ledger_status),
    ("POST", "/foreshadow/ledger/scope", handle_foreshadow_ledger_scope),
    # 交接稿（2026-10-20，v0.10）
    ("GET", "/handoff/index", handle_handoff_index),
    ("POST", "/handoff/export", handle_handoff_export),
)
