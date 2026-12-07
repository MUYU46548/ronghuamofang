# -*- coding: utf-8 -*-
"""空书预检：一本书什么都还没有的时候，先说清“缺什么、去哪补”。

## 为什么要它

用户在空工作区点“运行”，拿到的是一句“缺素材”——或者更糟，直接开跑，
把 token 烧在一本连书名都没填的树上。缺的不是检查，是**逐项点名 + 处置方向**：
“未完成”三个字不构成下一步动作。

## 判据（每一项都是同一个形状）

    {id, label, status, required, detail, fix, evidence}

- `status` ∈ `ok` / `missing` / `warn`；
- `required=True` 且不 ok → 退出码 1（能当开工前的闸用）；
- `fix` 必须指到具体文件 / 界面入口 —— 指不到的条目不算合格；
- 没有东西可查时如实说“还没到这一步”，**不拿 0 命中冒充通过**。

## 边界

- 只读：不写盘、不调模型。
- 只回答“能不能开始”，不评判创作质量（那是 `doc-audit` 与判定引擎的事）。
- 世界规则表为空 = **这一层没生效**，不是“查过没问题”（沿用 `utils.world_rules` 的口径）。
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

PROJECT_REL = "config/project.yaml"
SYSTEM_REL = "config/system.yaml"
MATERIALS_REL = "materials/raw"
SETTING_REL = "data/setting/setting.json"
SPEC_REL = "data/spec/spec.json"
GLOBAL_REL = "data/outline/global.md"
CHAPTER_OUTLINE_REL = "data/outline/chapters"

STATUS_OK = "ok"
STATUS_MISSING = "missing"
STATUS_WARN = "warn"

MUST = True
OPTIONAL = False

#: 书名占位符：出厂模板与首启向导留下的“示例书名（待填写）”
#: ⚠️ 作者 2026-12-07 实测：“如果书名真的是 `示例书名（待填写）`，整个项目就废掉了”。
#: 判据只剩前面这段，**不再靠“他自己别写这个名字”**：写入端会拒收（见
#: `utils.project_config.set_book_fields`），归档/建书端按这个名字处理（见
#: `switch_book.PLACEHOLDER_BOOK`），四处共用这一份词表。
PLACEHOLDER_MARKS = ("待填写", "待定书名", "示例书名")


def is_placeholder_name(name):
    """这个名字是不是“还没起名”（空 / 含占位词）。三处调用点共用，别再各写一份。"""
    s = str(name or "").strip()
    return (not s) or any(mark in s for mark in PLACEHOLDER_MARKS)

#: 单章字数区间的绝对边界（与 `/config/target_words` 同口径）
TW_MIN, TW_MAX = 500, 30000


def _load_yaml(root, rel):
    """读一份 YAML；不存在/读不了都如实返回原因（不静默给空 dict）。"""
    p = Path(root) / rel
    if not p.is_file():
        return {}, "文件不存在：%s" % rel
    try:
        from utils.config_io import load_config_yaml
        data = load_config_yaml(str(p))
        return (data if isinstance(data, dict) else {}), ""
    except Exception as exc:                                   # noqa: BLE001
        return {}, "%s 读不了（%s: %s）" % (rel, type(exc).__name__, exc)


def _item(iid, label, status, required, detail, fix, evidence=""):
    return {
        "id": iid,
        "label": label,
        "status": status,
        "required": bool(required),
        "detail": detail,
        "fix": fix,
        "evidence": evidence,
    }


def _as_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------- 各项检查

def _check_book(proj, proj_err):
    """书名 / 题材 / 章数 —— 三项都读同一份 project.yaml。"""
    book = (proj or {}).get("book") or {}
    if not isinstance(book, dict):
        book = {}
    items = []

    name = str(book.get("name") or "").strip()
    evid = "%s: book.name" % PROJECT_REL
    if proj_err:
        items.append(_item("book_name", "书名", STATUS_MISSING, MUST,
                           "读不到项目配置：%s" % proj_err,
                           "补 %s（模板在出厂工作区里有）" % PROJECT_REL, evid))
    elif not name:
        items.append(_item("book_name", "书名", STATUS_MISSING, MUST,
                           "书名是空的",
                           "%s → book.name，或界面“设置 → 项目信息”里填" % PROJECT_REL,
                           evid))
    elif any(mark in name for mark in PLACEHOLDER_MARKS):
        items.append(_item("book_name", "书名", STATUS_MISSING, MUST,
                           "书名还是占位符：%s" % name,
                           "%s → book.name（换成真书名）" % PROJECT_REL, evid))
    else:
        items.append(_item("book_name", "书名", STATUS_OK, MUST, name, "", evid))

    genre = str(book.get("genre") or "").strip()
    if genre:
        items.append(_item("book_genre", "题材", STATUS_OK, OPTIONAL, genre, "",
                           "%s: book.genre" % PROJECT_REL))
    else:
        items.append(_item(
            "book_genre", "题材", STATUS_WARN, OPTIONAL,
            "题材空着：阶段 2 会按通用题材写，容易写得不伦不类",
            "%s → book.genre（如“悬疑 / 奇幻 / 现实主义”）" % PROJECT_REL,
            "%s: book.genre" % PROJECT_REL))

    chapters = _as_int(book.get("chapters"))
    if chapters is None or chapters <= 0:
        cur = book.get("chapters")
        detail = ("章数没填" if cur in (None, "") else
                  "章数不是正整数（当前：%r）" % (cur,))
        items.append(_item("book_chapters", "章数", STATUS_MISSING, MUST, detail,
                           "%s → book.chapters（全书总章数）" % PROJECT_REL,
                           "%s: book.chapters" % PROJECT_REL))
    else:
        items.append(_item("book_chapters", "章数", STATUS_OK, MUST,
                           "%d 章" % chapters, "",
                           "%s: book.chapters" % PROJECT_REL))
    return items, (book if isinstance(book, dict) else {})


def _check_target_words(cfg, cfg_err):
    """单章字数区间：必须是 [low, high] 列表（写成 dict 会让消费方全线炸）。"""
    rel = "%s: chapter.target_words" % SYSTEM_REL
    if cfg_err:
        return _item("target_words", "单章字数区间", STATUS_MISSING, MUST,
                     "读不到系统配置：%s" % cfg_err,
                     "补 %s（出厂工作区自带）" % SYSTEM_REL, rel)
    chapter = (cfg or {}).get("chapter")
    tw = chapter.get("target_words") if isinstance(chapter, dict) else None
    if not isinstance(tw, (list, tuple)) or len(tw) < 2:
        return _item("target_words", "单章字数区间", STATUS_MISSING, MUST,
                     "chapter.target_words 不是 [下限, 上限] 列表（当前：%r）" % (tw,),
                     '%s 写成 [4000, 7200] 这样的列表，或在界面“设置 → 预算与止烧 → 单章字数”里改' % SYSTEM_REL,
                     rel)
    low, high = _as_int(tw[0]), _as_int(tw[1])
    if low is None or high is None or not (TW_MIN <= low < high <= TW_MAX):
        return _item("target_words", "单章字数区间", STATUS_MISSING, MUST,
                     "区间不合法：[%r, %r]（要求 %d ≤ 下限 < 上限 ≤ %d）"
                     % (tw[0], tw[1], TW_MIN, TW_MAX),
                     "%s，或界面“设置 → 预算与止烧 → 单章字数”" % SYSTEM_REL, rel)
    return _item("target_words", "单章字数区间", STATUS_OK, MUST,
                 "%d–%d 个汉字/章（只计汉字）" % (low, high), "", rel)


def _check_materials(root):
    """素材：阶段 1 的唯一输入。判据与 stage1 同源（`utils.meta_detect` 排掉元文件）。"""
    rel = MATERIALS_REL
    d = Path(root) / MATERIALS_REL
    if not d.is_dir():
        return _item("materials", "素材卡", STATUS_MISSING, MUST,
                     "目录不存在：%s" % rel,
                     "把素材放进 %s（.md/.txt/.docx 都行；原始碎片放 materials/original_scraps/）"
                     % MATERIALS_REL, rel)
    try:
        from utils.meta_detect import iter_material_files
        files, _warnings, metas = iter_material_files(d)
    except Exception as exc:                                   # noqa: BLE001
        return _item("materials", "素材卡", STATUS_WARN, OPTIONAL,
                     "素材目录扫不了（%s: %s）" % (type(exc).__name__, exc),
                     "检查 %s 的权限/编码" % MATERIALS_REL, rel)
    if not files:
        extra = "（目录里只有 %d 份登记表/元文件，那些不算素材）" % len(metas) if metas else ""
        return _item("materials", "素材卡", STATUS_MISSING, MUST,
                     "素材目录是空的%s" % extra,
                     "放进 %s 后重跑（也可以先放 materials/original_scraps/ 的碎片）"
                     % MATERIALS_REL, rel)
    return _item("materials", "素材卡", STATUS_OK, MUST,
                 "%d 份素材" % len(files), "", rel)


def _check_world_rules(root):
    """世界规则表：空表 = 这一层没生效（不阻塞开写，但必须说出来）。"""
    rel = "config/world_rules.yaml / data/setting/setting.json 的 world.rules"
    try:
        from utils.world_rules import load_rules
        loaded = load_rules(root)
    except Exception as exc:                                   # noqa: BLE001
        return _item("world_rules", "世界规则表", STATUS_WARN, OPTIONAL,
                     "规则表读不了（%s: %s）" % (type(exc).__name__, exc),
                     "检查 config/world_rules.yaml 的 YAML 语法", rel)
    if loaded.get("error"):
        return _item("world_rules", "世界规则表", STATUS_WARN, OPTIONAL,
                     "规则表有问题：%s" % loaded["error"],
                     "按报错修 config/world_rules.yaml", rel)
    rules = loaded.get("rules") or []
    if not rules:
        return _item("world_rules", "世界规则表", STATUS_WARN, OPTIONAL,
                     "一条规则都没有：这一层没生效（不是“查过没问题”）",
                     "在 config/world_rules.yaml 写规则（每条带 forbidden 列表），"
                     "或写进 setting.json 的 world.rules", rel)
    return _item("world_rules", "世界规则表", STATUS_OK, OPTIONAL,
                 "%d 条（来源：%s）" % (len(rules), loaded.get("source")), "", rel)


def _check_discuss(root):
    """已定稿的书级讨论（没有也能写，只是规格书得手填）。"""
    rel = "data/discuss/book/"
    try:
        from utils.discuss_to_spec import decided_threads
        decided, pending = decided_threads(root)
    except Exception as exc:                                   # noqa: BLE001
        return _item("discuss", "已定稿讨论", STATUS_WARN, OPTIONAL,
                     "读不了讨论目录（%s: %s）" % (type(exc).__name__, exc),
                     "检查 %s 下的 json 是否可读" % rel, rel)
    if decided:
        return _item("discuss", "已定稿讨论", STATUS_OK, OPTIONAL,
                     "%d 篇已定稿" % len(decided), "", rel)
    if pending:
        return _item("discuss", "已定稿讨论", STATUS_MISSING, OPTIONAL,
                     "有 %d 篇还在聊、没有一篇定稿" % len(pending),
                     "写作讨论页把结论“定稿”，再跑“并进规格书”（%s）" % rel, rel)
    return _item("discuss", "已定稿讨论", STATUS_MISSING, OPTIONAL,
                 "还没开过书级讨论",
                 "写作讨论页开一篇（可选：直接填规格书也行）", rel)


def _check_spec(root):
    """规格书：这本书是什么故事（`data/spec/spec.json` 的 brain）。"""
    rel = SPEC_REL
    p = Path(root) / SPEC_REL
    if not p.is_file():
        return _item("spec", "规格书", STATUS_MISSING, OPTIONAL,
                     "还没有 %s" % rel,
                     "界面“写前问询台”答题生成，或讨论页定稿后“并进规格书”", rel)
    try:
        spec = json.loads(p.read_text(encoding="utf-8"))
    except Exception as exc:                                   # noqa: BLE001
        return _item("spec", "规格书", STATUS_MISSING, OPTIONAL,
                     "规格书解析失败（%s: %s）" % (type(exc).__name__, exc),
                     "修好 %s 的 JSON（问询台保存会自动备份旧版）" % rel, rel)
    brain = spec.get("brain") if isinstance(spec, dict) else None
    if not isinstance(brain, dict):
        return _item("spec", "规格书", STATUS_MISSING, OPTIONAL,
                     "规格书里没有 brain（故事内核）",
                     "回问询台答一轮，让 brain 有内容", rel)
    filled = [k for k, v in brain.items() if (str(v).strip() if not isinstance(v, list)
                                             else any(str(x).strip() for x in v))]
    if not filled:
        return _item("spec", "规格书", STATUS_MISSING, OPTIONAL,
                     "规格书的 brain 全空（骨架在、内容没有）",
                     "回问询台答题，或从定稿讨论“并进规格书”", rel)
    return _item("spec", "规格书", STATUS_OK, OPTIONAL,
                 "brain 已填 %d 项：%s" % (len(filled), "、".join(sorted(filled)[:6])),
                 "", rel)


def _check_setting(root):
    """设定集：四顶层键 + 至少有一类内容。"""
    rel = SETTING_REL
    p = Path(root) / SETTING_REL
    if not p.is_file():
        return _item("setting", "设定集", STATUS_MISSING, OPTIONAL,
                     "还没有 %s（阶段 1 的产物）" % rel,
                     "跑阶段 1（素材 → 设定集），或在界面“设定”里手建", rel)
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception as exc:                                   # noqa: BLE001
        return _item("setting", "设定集", STATUS_MISSING, OPTIONAL,
                     "设定集解析失败（%s: %s）" % (type(exc).__name__, exc),
                     "修好 %s 或重跑阶段 1（会先备份）" % rel, rel)
    if not isinstance(data, dict):
        return _item("setting", "设定集", STATUS_MISSING, OPTIONAL,
                     "设定集顶层不是对象", "重跑阶段 1", rel)
    counts = {}
    for key in ("characters", "world", "plot_fragments", "timeline"):
        val = data.get(key)
        if isinstance(val, list):
            counts[key] = len(val)
        elif isinstance(val, dict):
            counts[key] = sum(len(v) for v in val.values() if isinstance(v, list))
        else:
            counts[key] = 0
    missing_keys = [k for k in ("characters", "world", "plot_fragments", "timeline")
                    if k not in data]
    total = sum(counts.values())
    detail = "、".join("%s %d" % (k, counts[k]) for k in
                      ("characters", "world", "plot_fragments", "timeline"))
    if missing_keys:
        return _item("setting", "设定集", STATUS_WARN, OPTIONAL,
                     "缺顶层键：%s（现有：%s）" % ("、".join(missing_keys), detail),
                     "重跑阶段 1，或用界面“设定”页补上这四个键", rel)
    if total == 0:
        return _item("setting", "设定集", STATUS_WARN, OPTIONAL,
                     "四个顶层键都在，但一条内容都没有",
                     "跑阶段 1 归并素材，或在界面“设定”页手填", rel)
    return _item("setting", "设定集", STATUS_OK, OPTIONAL, detail, "", rel)


def _check_outline_global(root, chapters):
    """整体大纲：存在 + 四节 + 章节规划条数与章数一致 + 每条有标题和概要。"""
    items = []
    rel = GLOBAL_REL
    p = Path(root) / rel
    if not p.is_file():
        items.append(_item("outline_global", "整体大纲", STATUS_MISSING, OPTIONAL,
                           "还没有 %s（阶段 2 的产物）" % rel,
                           "跑阶段 1–2，或在界面“大纲”页手写后走审批门", rel))
        return items
    try:
        from utils.outline_struct import parse_global
        text = p.read_text(encoding="utf-8", errors="replace")
        struct = parse_global(text)
    except Exception as exc:                                   # noqa: BLE001
        items.append(_item("outline_global", "整体大纲", STATUS_WARN, OPTIONAL,
                           "整体大纲解析失败（%s: %s）" % (type(exc).__name__, exc),
                           "重跑阶段 2（会先备份旧版到 data/outline/history/）", rel))
        return items

    acts = struct.get("acts") or {}
    empty_acts = [a for a in ("起", "承", "转", "合") if not (acts.get(a) or "").strip()]
    plan = struct.get("plan") or []
    only_title = [pl.get("title") for pl in plan if not (pl.get("tail") or "").strip()]
    expected = struct.get("expected_chapters")

    problems = []
    if empty_acts:
        problems.append("四节里空着：%s" % "、".join(empty_acts))
    if only_title:
        problems.append("%d 条章节规划只有标题没有概要（%s…）"
                        % (len(only_title), "、".join(str(t) for t in only_title[:3])))
    if chapters and not plan:
        problems.append("章节规划一条都没有")
    if problems:
        items.append(_item("outline_global", "整体大纲", STATUS_WARN, OPTIONAL,
                           "；".join(problems),
                           "界面“大纲”页补四节与章节概要，再跑第 2 阶段审批", rel))
    else:
        items.append(_item("outline_global", "整体大纲", STATUS_OK, OPTIONAL,
                           "四节齐全；章节规划 %d 条" % len(plan), "", rel))

    if chapters:
        if expected is None:
            items.append(_item("outline_plan_count", "章数与大纲", STATUS_WARN, OPTIONAL,
                               "整体大纲里没有“预计章节数”，无法和 book.chapters=%d 对账"
                               % chapters,
                               "在 %s 的“## 预计章节数”下写章数" % rel, rel))
        elif int(expected) != int(chapters):
            items.append(_item("outline_plan_count", "章数与大纲", STATUS_WARN, OPTIONAL,
                               "整体大纲写 %d 章，配置写 %d 章（差 %+d）"
                               % (int(expected), int(chapters), int(expected) - int(chapters)),
                               "统一两者：改 %s 的 book.chapters，或改大纲的“预计章节数”"
                               % PROJECT_REL, "%s: ## 预计章节数" % rel))
        elif plan and len(plan) != int(chapters):
            items.append(_item("outline_plan_count", "章数与大纲", STATUS_WARN, OPTIONAL,
                               "预计 %d 章，章节规划只列了 %d 条（差 %+d）"
                               % (int(chapters), len(plan), len(plan) - int(chapters)),
                               "在 %s 的“## 章节规划”补齐/删掉多余条目" % rel, rel))
        else:
            items.append(_item("outline_plan_count", "章数与大纲", STATUS_OK, OPTIONAL,
                               "%d 章，章节规划 %d 条，对得上" % (int(chapters), len(plan)),
                               "", rel))
    return items


def _check_outline_chapters(root, chapters):
    """逐章大纲：生成了几章、缺哪几章、有哪章字段不全。"""
    rel = CHAPTER_OUTLINE_REL
    d = Path(root) / rel
    if not d.is_dir():
        return _item("outline_chapters", "逐章大纲", STATUS_MISSING, OPTIONAL,
                     "还没有 %s（阶段 3 的产物）" % rel,
                     "跑阶段 3（逐章大纲），或在界面“大纲 → 逐章”里补", rel)
    have = set()
    for f in d.glob("*.md"):
        n = _as_int(f.stem)
        if n and n > 0:
            have.add(n)
    if not have:
        return _item("outline_chapters", "逐章大纲", STATUS_MISSING, OPTIONAL,
                     "%s 里没有可识别的章节大纲（文件名要 NN.md）" % rel,
                     "跑阶段 3，或把逐章大纲按 01.md、02.md… 命名", rel)
    problems = []
    if chapters:
        want = set(range(1, int(chapters) + 1))
        missing = sorted(want - have)
        extra = sorted(have - want)
        if missing:
            problems.append("缺第 %s 章" % "、".join(str(n) for n in missing[:8])
                            + ("…（共 %d 章）" % len(missing) if len(missing) > 8 else ""))
        if extra:
            problems.append("多出第 %s 章（超出 book.chapters=%d）"
                            % ("、".join(str(n) for n in extra[:8]), int(chapters)))
    broken = []
    try:
        from stage3_chapter_outline import check_chapter_outline
        for n in sorted(have)[:200]:
            p = d / ("%02d.md" % n)
            if not p.is_file():
                p = d / ("%d.md" % n)
            if not p.is_file():
                continue
            ok, errs = check_chapter_outline(str(p))
            if not ok:
                broken.append("第 %d 章 %s" % (n, "、".join(errs[:2])))
    except Exception as exc:                                   # noqa: BLE001
        problems.append("字段校验跑不了（%s: %s）" % (type(exc).__name__, exc))
    if broken:
        problems.append("%d 章字段不全（首例：%s）" % (len(broken), broken[0]))
    if problems:
        return _item("outline_chapters", "逐章大纲", STATUS_WARN, OPTIONAL,
                     "；".join(problems),
                     "重跑缺口那几章的阶段 3，或按“核心事件/涉及角色/功能”补字段", rel)
    return _item("outline_chapters", "逐章大纲", STATUS_OK, OPTIONAL,
                 "已生成 %d 章，字段齐全" % len(have), "", rel)


# ---------------------------------------------------------------- 汇总

def collect(root="."):
    """跑完所有检查，返回结构化预检结果（形状见模块顶部）。"""
    root = Path(root)
    proj, proj_err = _load_yaml(root, PROJECT_REL)
    cfg, cfg_err = _load_yaml(root, SYSTEM_REL)

    items = []
    book_items, book = _check_book(proj, proj_err)
    items.extend(book_items)
    items.append(_check_target_words(cfg, cfg_err))
    items.append(_check_materials(root))
    items.append(_check_world_rules(root))
    items.append(_check_discuss(root))
    items.append(_check_spec(root))
    items.append(_check_setting(root))

    chapters = _as_int(book.get("chapters")) or 0
    items.extend(_check_outline_global(root, chapters))
    items.append(_check_outline_chapters(root, chapters))

    blocking = [it for it in items if it["required"] and it["status"] != STATUS_OK]
    optional = [it for it in items if not it["required"] and it["status"] != STATUS_OK]
    passed = [it for it in items if it["status"] == STATUS_OK]
    next_steps = [it["fix"] for it in blocking + optional if it["fix"]]

    if blocking:
        summary = ("%d 项必须补、%d 项可选/还没到、%d 项通过 —— 现在开不了工，"
                   "按下面的处置逐条补" % (len(blocking), len(optional), len(passed)))
    elif optional:
        summary = ("%d 项通过；%d 项可选/还没到（不阻塞开写）：%s"
                   % (len(passed), len(optional),
                      "、".join(it["label"] for it in optional[:5])))
    else:
        summary = "%d 项全部通过：这本书可以开工" % len(passed)

    return {
        "ok": not blocking,
        "root": str(root),
        "book": {
            "name": str(book.get("name") or ""),
            "genre": str(book.get("genre") or ""),
            "chapters": chapters or None,
        },
        "items": items,
        "counts": {"ok": len(passed), "blocking": len(blocking),
                   "optional": len(optional), "total": len(items)},
        "blocking": [it["id"] for it in blocking],
        "next": next_steps,
        "summary": summary,
        "checked_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }


MARK = {STATUS_OK: "✓", STATUS_MISSING: "✗", STATUS_WARN: "!"}


def _mark(item):
    """标记按“required”分开：可选且没做，不该画成红灯。"""
    if item["status"] == STATUS_OK:
        return "✓"
    if item["status"] == STATUS_WARN:
        return "!"
    return "✗" if item["required"] else "·"


def render_report(d):
    """人读的报告：先必须补，再可选，最后通过 —— 每一项缺的都当场给去处。"""
    lines = ["[preflight] 空书预检 · %s" % d.get("root", "")]
    book = d.get("book") or {}
    lines.append("  当前：书名=%s / 题材=%s / 章数=%s"
                 % (book.get("name") or "（空）",
                    book.get("genre") or "（空）",
                    book.get("chapters") or "（空）"))

    items = d.get("items") or []
    blocking = [it for it in items if it["required"] and it["status"] != STATUS_OK]
    optional = [it for it in items if not it["required"] and it["status"] != STATUS_OK]
    passed = [it for it in items if it["status"] == STATUS_OK]

    lines.append("")
    if blocking:
        lines.append("必须补（%d 项，不补开不了工）：" % len(blocking))
        for it in blocking:
            lines.append("  ✗ %s —— %s" % (it["label"], it["detail"]))
            if it.get("fix"):
                lines.append("      去哪补：%s" % it["fix"])
            if it.get("evidence"):
                lines.append("      证据：%s" % it["evidence"])
    else:
        lines.append("必须补：无 —— 开工所需的项都齐了")

    if optional:
        lines.append("可选 / 还没到（%d 项，不阻塞开写）：" % len(optional))
        for it in optional:
            lines.append("  %s %s —— %s" % (_mark(it), it["label"], it["detail"]))
            if it.get("fix"):
                lines.append("      怎么补：%s" % it["fix"])
    else:
        lines.append("可选 / 还没到：无 —— 后面的阶段产物也都在了")

    if passed:
        lines.append("通过（%d 项）：" % len(passed))
        for it in passed:
            lines.append("  ✓ %s —— %s" % (it["label"], it["detail"]))

    lines.append("")
    lines.append("总结：%s" % d.get("summary", ""))
    return "\n".join(lines)
