# -*- coding: utf-8 -*-
"""设定集 + 大纲体检（`nfctl doc-audit`）—— 只报证据，不改一个字。

## 它查什么（都是“人能一眼看出、机器能复算”的硬伤）

设定集 `data/setting/setting.json`：

1. **同名条目说法不一**：设定集与素材卡同一个人，`身份/简介/性格` 的写法不一样；
   同目录里两张同名卡互相打架（`material_state.detect_conflicts` 同一份判据）；
2. **字段空着**：角色有名字有内容，但“角色定位”空着；
3. **只有名字没有内容**：整条除了 `name` 什么都没有（写进任务书等于没写）；
4. **时间线顺序矛盾**：`timeline` 排在前的事件年份比后面的大。

大纲 `data/outline/global.md` + `data/outline/chapters/NN.md`：

5. **出现设定里没有的人/地**（词面反查：人名取章大纲的“涉及角色”字段，
   地名按后缀推断，都标“疑似”）；
6. **篇幅合计与章数对不上**：`book.target_words` 落在 `章数 × 单章区间` 之外，
   或“预计章节数 / 章节规划条数”与 `book.chapters` 不一致；
7. **卷弧断档**：`data/outline/volumes/plan.json` 里各卷章范围有空隙/重叠/没盖满全书。

## 判据与边界

- 每条命中必须带“文件 + 条目 + 原句”；**没有东西可查时明说“没查到”**，
  不拿“0 命中”冒充通过（空 ≠ 通过）。
- 不做语义级正典冲突（总账 D5 已拍板不做）：只比词面，人/地识别是启发式，
  命中的一律标“疑似”，由作者定夺。
- 只读：不写盘、不调模型。怎么改是作者的事 —— 本模块一个字都不动。
- `error` = 硬矛盾（同名两条 / 跨文件说法不一 / 时间线倒序 / 章数对不上）；
  `warn` = 需要人看一眼；`info` = 没东西可查。退出码只看 `error`。
"""

from __future__ import annotations

import json
import re
from pathlib import Path

SETTING_REL = "data/setting/setting.json"
MATERIALS_REL = "materials/raw"
GLOBAL_REL = "data/outline/global.md"
CHAPTER_OUTLINE_REL = "data/outline/chapters"
PROJECT_REL = "config/project.yaml"
SYSTEM_REL = "config/system.yaml"
VOLUME_PLAN_REL = "data/outline/volumes/plan.json"

ERROR = "error"
WARN = "warn"
INFO = "info"

#: 素材卡上承载“身份/简介/性格”的字段名（写法差异大，尽量认全）
CARD_ROLE_KEYS = ("身份", "角色", "定位", "职业", "阵营", "归属")
CARD_DESC_KEYS = ("简介", "描述", "概述", "说明", "背景", "外号", "特征")
CARD_TRAIT_KEYS = ("性格", "特质", "特点", "特征", "脾性")

#: 设定集里的“空值”与 material_state 同口径
EMPTY_VALUES = {"", "无", "待填充", "待定", "未知", "暂无", "n/a", "na", "none", "null",
                "-", "—", "（待补充）", "待补充"}

#: 人/地识别里不算专名的词
GENERIC_PERSONS = {
    "众人", "所有人", "有人", "旁人", "对方", "一人", "两人", "三人", "数人",
    "主角", "配角", "反派", "群像", "无名氏", "无",
    "他", "她", "他们", "她们", "某人", "自己",
}

#: 地名后缀（按长度倒序匹配，先认“平原/要塞”这类双字后缀）
PLACE_SUFFIXES = ("平原", "荒野", "要塞", "港口", "码头", "密林", "洞窟",
                  "城", "镇", "村", "寨", "山", "岭", "峰", "谷", "河", "江",
                  "湖", "海", "岛", "港", "关", "寺", "塔", "楼", "宫", "殿",
                  "府", "坊", "巷", "街", "林", "洞", "渡", "桥", "州", "郡")
PLACE_RE = re.compile(r"([\u4e00-\u9fa5]{2,5}?)(%s)" % "|".join(PLACE_SUFFIXES))

#: 地名前面常粘的动词/介词（“回到青石城”里要剥掉“回到”）
LEAD_CHARS = "在到回去进出往向从被把和与的了着过将并且也都就又才还只更很太真再即则而或及以于对为是把被让叫给"

#: 紧贴地名的那类介词/趋向动词：从**最后一个**这种字后面切（“传信到陌上城” → “陌上城”）
SEVER_CHARS = "到往向从在回去进出过来"

#: 地点词里明显不是“专名”的通用说法
GENERIC_PLACES = {
    "城门", "城墙", "城里", "城外", "城中", "城内", "山脚", "山上", "山顶", "山腰",
    "河边", "河边", "湖边", "海边", "街头", "巷口", "楼上", "楼下", "门口", "门外",
    "宫里", "殿前", "殿内", "府上", "关外", "关内", "渡口", "桥头", "路口", "街口",
    "空地", "平原", "荒野", "密林", "洞窟", "港口", "码头",
}


def _finding(area, severity, file, entry, quote, detail, fix="", check=""):
    return {
        "area": area,
        "severity": severity,
        "file": file,
        "entry": entry,
        "quote": quote,
        "detail": detail,
        "fix": fix,
        "check": check,
    }


def _clean(text):
    return re.sub(r"\s+", "", str(text or ""))


def _is_empty(value):
    return _clean(value).lower() in {x.lower() for x in EMPTY_VALUES}


def _line_with(text, needle, limit=120):
    """取包含 needle 的那一行（原句）；取不到就退回 needle 本身。"""
    needle = str(needle or "")
    for line in (text or "").splitlines():
        if needle and needle in line:
            return line.strip()[:limit]
    return needle[:limit]


def _load_yaml(root, rel):
    p = Path(root) / rel
    if not p.is_file():
        return {}
    try:
        from utils.config_io import load_config_yaml
        data = load_config_yaml(str(p))
        return data if isinstance(data, dict) else {}
    except Exception:                                          # noqa: BLE001
        return {}


def _load_setting(root):
    """返回 (setting_dict, error_text)。错误必须念出来，不静默当空。"""
    p = Path(root) / SETTING_REL
    if not p.is_file():
        return None, "文件不存在"
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception as exc:                                   # noqa: BLE001
        return None, "解析失败（%s: %s）" % (type(exc).__name__, exc)
    if not isinstance(data, dict):
        return None, "顶层不是对象"
    return data, ""


def _world_items(world):
    """world 下的条目：locations / factions / magic_system / items（也认 dict 形态）。"""
    out = []
    if isinstance(world, dict):
        for key, val in world.items():
            if isinstance(val, list):
                for it in val:
                    if isinstance(it, dict):
                        out.append((key, it))
    elif isinstance(world, list):
        for it in world:
            if isinstance(it, dict):
                out.append(("world", it))
    return out


# ---------------------------------------------------------------- 设定集体检

def _audit_setting(root, findings, notes):
    """设定集侧：空字段 / 只有名字 / 同名重复 / 时间线乱序 / 跨文件说法不一。"""
    data, err = _load_setting(root)
    if data is None:
        notes.append("设定集：没查到 %s（%s）—— 不是“没问题”，是没东西可查"
                     % (SETTING_REL, err))
        if err and err != "文件不存在":
            findings.append(_finding("setting", ERROR, SETTING_REL, "（整份文件）", err,
                                     "设定集读不了，后面的检查全部做不了",
                                     "修好 JSON，或重跑阶段 1（会先备份旧版）",
                                     "setting.parse"))
        return None

    try:
        from utils.setting_schema import normalize_character
    except Exception:                                          # noqa: BLE001
        normalize_character = None

    chars = data.get("characters")
    if not isinstance(chars, list):
        chars = []

    # ---- 1. 角色：只有名字 / 字段空着 ----
    names = []
    for i, raw in enumerate(chars, 1):
        if not isinstance(raw, dict):
            continue
        name = str(raw.get("name") or raw.get("名称") or "").strip()
        if not name:
            findings.append(_finding(
                "setting", WARN, SETTING_REL, "第 %d 条角色（没有 name）" % i,
                json.dumps(raw, ensure_ascii=False)[:120],
                "角色条目没有名字，注入任务书时等于一个空条目",
                "补 name，或删掉这条", "setting.char_no_name"))
            continue
        names.append(name)
        if normalize_character is not None:
            norm = normalize_character(raw) or {}
        else:
            norm = {"kind": raw.get("role") or "", "traits": raw.get("traits") or [],
                    "abilities": [], "relations": [], "snippet": raw.get("snippet") or ""}
        content = [norm.get("kind"), norm.get("snippet")]
        content += list(norm.get("traits") or []) + list(norm.get("abilities") or [])
        content += list(norm.get("relations") or [])
        if not any(str(c).strip() for c in content):
            findings.append(_finding(
                "setting", WARN, SETTING_REL, name,
                json.dumps(raw, ensure_ascii=False)[:120],
                "整条只有名字：定位、性格、简介全空 —— 写作阶段拿到的是一行空卡",
                "补 role / traits / snippet（或从素材卡带过来）",
                "setting.name_only"))
            continue
        role = str(norm.get("kind") or "").strip()
        if not role:
            findings.append(_finding(
                "setting", WARN, SETTING_REL, name,
                json.dumps(raw, ensure_ascii=False)[:120],
                "“角色定位”（role）空着：谁是谁说不清",
                "补 role（如“主角 / 反派 / 引路人”）", "setting.role_empty"))

    # ---- 2. 同名条目（设定集内部） ----
    dup = {}
    for n in names:
        dup[n] = dup.get(n, 0) + 1
    for n, cnt in dup.items():
        if cnt > 1:
            findings.append(_finding(
                "setting", ERROR, SETTING_REL, n,
                "“%s”在设定集里出现 %d 次" % (n, cnt),
                "同名两条会让下游（注入 / 出场统计 / 词条链接）指向哪一个都不确定",
                "合并成一条，或改名区分（同名不同物也应改名）",
                "setting.dup_name"))

    # ---- 3. 世界条目：只有名字 ----
    for group, it in _world_items(data.get("world")):
        name = str(it.get("name") or "").strip()
        if not name:
            continue
        payload = [it.get(k) for k in ("snippet", "summary", "desc", "description",
                                       "note", "说明", "描述", "facts")]
        payload += [it.get(k) for k in ("tags", "类型", "kind", "type")]
        if not any(str(v).strip() for v in payload if v is not None):
            findings.append(_finding(
                "setting", WARN, SETTING_REL, "%s/%s" % (group, name),
                json.dumps(it, ensure_ascii=False)[:120],
                "只有名字没有内容（%s 类目）" % group,
                "补一句描述，或从素材卡补全", "setting.world_name_only"))

    # ---- 4. 时间线顺序 ----
    _audit_timeline(data, findings, notes)

    return data


def _year_of(entry):
    """从 timeline 条目取年份（int / 数字串 / “第N年”）。取不到返回 None。"""
    if not isinstance(entry, dict):
        return None
    raw = entry.get("year")
    if raw is None:
        raw = entry.get("年份") or entry.get("time") or entry.get("时间")
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        return int(raw)
    m = re.search(r"-?\d+", str(raw))
    return int(m.group(0)) if m else None


def _audit_timeline(data, findings, notes):
    timeline = data.get("timeline")
    if not isinstance(timeline, list) or not timeline:
        notes.append("时间线：setting.json 的 timeline 是空的 —— 顺序矛盾无从产生"
                     "（不当作通过）")
        return
    dated = []
    for i, it in enumerate(timeline, 1):
        y = _year_of(it)
        ev = str((it or {}).get("event") or (it or {}).get("事件") or "").strip() \
            if isinstance(it, dict) else str(it)
        if y is not None:
            dated.append({"i": i, "year": y, "event": ev})
    if len(dated) < 2:
        notes.append("时间线：%d 条里只有 %d 条写了年份 —— 顺序判不了（缺年份不算错）"
                     % (len(timeline), len(dated)))
        return
    for a, b in zip(dated, dated[1:]):
        if b["year"] < a["year"]:
            findings.append(_finding(
                "setting", ERROR, SETTING_REL,
                "时间线 第 %d 条 → 第 %d 条" % (a["i"], b["i"]),
                "“%s”（第 %s 年） → “%s”（第 %s 年）"
                % (a["event"], a["year"], b["event"], b["year"]),
                "排在前的事件年份更大：时间线倒序（要么改年份，要么调顺序）",
                "改 year 或调整条目次序；写不准的年份留 null 比写错强",
                "setting.timeline_order"))


def _audit_cross_file(root, setting, findings, notes):
    """设定集 vs 素材卡：同名条目同一字段说法不一。"""
    try:
        from utils.material_state import collect_cards, detect_conflicts
    except Exception as exc:                                   # noqa: BLE001
        notes.append("跨文件对账：素材卡判据载入失败（%s）" % exc)
        return
    mdir = Path(root) / MATERIALS_REL
    if not mdir.is_dir():
        notes.append("跨文件对账：没查到 %s —— 设定集与素材卡的说法没法对" % MATERIALS_REL)
        return
    cards = collect_cards(str(mdir))
    if not cards:
        notes.append("跨文件对账：%s 里没有可解析的素材卡（要 `# 角色：名字` 那种格式）"
                     % MATERIALS_REL)
        return

    # ---- a. 素材卡之间（同一份判据，只报机器裁不了的） ----
    for conf in detect_conflicts(cards):
        if conf.get("severity") != "review":
            continue
        vals = conf.get("values") or []
        quote = " ｜ ".join("%s：%s" % (v.get("file") or v.get("source") or "?",
                                      str(v.get("value"))[:40]) for v in vals[:4])
        findings.append(_finding(
            "setting", ERROR, MATERIALS_REL, conf.get("name", ""),
            quote,
            "同名卡在“%s”上写法不一（%d 份卡），机器判不出哪个对"
            % (conf.get("field", ""), len(vals)),
            "在界面“素材分歧”里逐条裁决，或改卡统一口径",
            "setting.card_conflict"))

    # ---- b. 设定集 vs 素材卡 ----
    if not isinstance(setting, dict):
        return
    chars = setting.get("characters") if isinstance(setting.get("characters"), list) else []
    by_name = {}
    for it in chars:
        if not (isinstance(it, dict) and it.get("name")):
            continue
        name = str(it["name"]).strip()
        # 同名多条时取“内容最全”的那条来比：空壳条目会把有内容的那条盖掉
        # （2026-12-06 实测：设定集里同名两条，先空后满，跨文件对账整段静默跳过）
        score = sum(1 for k in ("role", "snippet", "traits", "relations", "abilities")
                    if str(it.get(k) or "").strip())
        if name not in by_name or score > by_name[name][0]:
            by_name[name] = (score, it)
    if not by_name:
        return
    for card in cards:
        name = card.get("name")
        entry = (by_name.get(name) or (0, None))[1]
        if not entry:
            continue
        flds = card.get("fields") or {}

        def _card_first(keys):
            for k in keys:
                v = flds.get(k)
                if v and not _is_empty(v):
                    return str(v).strip()
            return ""

        pairs = (
            ("身份", _card_first(CARD_ROLE_KEYS), str(entry.get("role") or "").strip()),
            ("简介", _card_first(CARD_DESC_KEYS), str(entry.get("snippet") or "").strip()),
        )
        for label, card_val, set_val in pairs:
            if not card_val or not set_val:
                continue
            if _clean(card_val) == _clean(set_val):
                continue
            if _clean(card_val) in _clean(set_val) or _clean(set_val) in _clean(card_val):
                continue      # 一个是另一个的子串：句子长短不同，不算矛盾
            findings.append(_finding(
                "setting", ERROR, SETTING_REL, name,
                "素材卡 %s：%s ｜ 设定集：%s"
                % (card.get("file") or "", card_val[:60], set_val[:60]),
                "同一个人“%s”的说法不一样（素材卡 vs 设定集）" % label,
                "以哪边为准是创作决策：确认后改设定集（重跑阶段 1）或改素材卡",
                "setting.cross_file"))

        traits = entry.get("traits")
        card_traits = _card_first(CARD_TRAIT_KEYS)
        if isinstance(traits, list) and traits and card_traits:
            known = "、".join(str(t) for t in traits)
            if not any(_clean(t) and _clean(t) in _clean(card_traits) for t in traits):
                findings.append(_finding(
                    "setting", WARN, SETTING_REL, name,
                    "素材卡 %s：%s ｜ 设定集 traits：%s"
                    % (card.get("file") or "", card_traits[:60], known[:60]),
                    "性格/特征两处没有一个词重合，可能只是措辞不同，也可能是两个人",
                    "看一眼就能定；不一致就统一口径", "setting.cross_file_traits"))


# ---------------------------------------------------------------- 大纲体检

def _audit_outline(root, setting, findings, notes):
    proj = _load_yaml(root, PROJECT_REL)
    cfg = _load_yaml(root, SYSTEM_REL)
    book = proj.get("book") if isinstance(proj.get("book"), dict) else {}
    chapters = 0
    try:
        chapters = int(book.get("chapters") or 0)
    except (TypeError, ValueError):
        chapters = 0

    p = Path(root) / GLOBAL_REL
    struct = None
    text = ""
    if not p.is_file():
        notes.append("整体大纲：没查到 %s（阶段 2 还没跑）" % GLOBAL_REL)
    else:
        text = p.read_text(encoding="utf-8", errors="replace")
        try:
            from utils.outline_struct import parse_global
            struct = parse_global(text)
        except Exception as exc:                               # noqa: BLE001
            findings.append(_finding("outline", WARN, GLOBAL_REL, "（整份文件）",
                                     text[:120], "整体大纲解析失败（%s）" % exc,
                                     "重跑阶段 2（先备份旧版）", "outline.parse"))
            struct = None

    # ---- 1. 章数对账 ----
    if struct is not None and chapters:
        expected = struct.get("expected_chapters")
        plan = struct.get("plan") or []
        if expected is not None and int(expected) != int(chapters):
            findings.append(_finding(
                "outline", ERROR, GLOBAL_REL, "## 预计章节数",
                "预计章节数：%s ｜ book.chapters：%d" % (expected, chapters),
                "大纲说 %s 章、配置说 %d 章（差 %+d）"
                % (expected, chapters, int(expected) - int(chapters)),
                "统一两者；不确定就以 book.chapters 为准改大纲",
                "outline.chapter_count"))
        if plan and len(plan) != int(chapters):
            findings.append(_finding(
                "outline", ERROR, GLOBAL_REL, "## 章节规划",
                "章节规划 %d 条 ｜ book.chapters：%d" % (len(plan), chapters),
                "章节规划条数与配置章数不一致（差 %+d）" % (len(plan) - int(chapters)),
                "补齐/删掉多余条目，或改 book.chapters", "outline.plan_count"))
        for pl in plan:
            tail = str(pl.get("tail") or "").strip()
            if not tail:
                findings.append(_finding(
                    "outline", WARN, GLOBAL_REL, str(pl.get("title") or ""),
                    _line_with(text, str(pl.get("title") or "")),
                    "这条章节规划只有标题没有概要 —— 写作阶段只能自己猜情节",
                    "补一句“这章发生什么”", "outline.plan_empty"))

    # ---- 2. 篇幅合计 vs 章数 ----
    tw = ((cfg.get("chapter") or {}) if isinstance(cfg.get("chapter"), dict) else {}).get(
        "target_words")
    target_total = 0
    try:
        target_total = int(book.get("target_words") or 0)
    except (TypeError, ValueError):
        target_total = 0
    if chapters and isinstance(tw, (list, tuple)) and len(tw) >= 2 and target_total:
        try:
            low, high = int(tw[0]), int(tw[1])
        except (TypeError, ValueError):
            low = high = 0
        if low and high:
            lo_total, hi_total = chapters * low, chapters * high
            if target_total < lo_total or target_total > hi_total:
                findings.append(_finding(
                    "outline", WARN, PROJECT_REL, "book.target_words",
                    "目标总量 %d 字 ｜ %d 章 × [%d, %d] = %d–%d 字"
                    % (target_total, chapters, low, high, lo_total, hi_total),
                    "按当前单章区间写满也到不了/会超出全书目标 %d 字 —— "
                    "要么改章数，要么改单章区间，要么改全书目标"
                    % target_total,
                    "改 book.chapters / chapter.target_words / book.target_words 之一",
                    "outline.word_budget"))

    # ---- 3. 大纲里的人 / 地 ----
    known_persons, known_places = _known_names(setting)
    texts = [("整体大纲", GLOBAL_REL, text)] if text else []

    ch_dir = Path(root) / CHAPTER_OUTLINE_REL
    ch_texts = []
    if ch_dir.is_dir():
        for f in sorted(ch_dir.glob("*.md")):
            try:
                ch_texts.append((f.stem, "%s/%s" % (CHAPTER_OUTLINE_REL, f.name),
                                 f.read_text(encoding="utf-8", errors="replace")))
            except OSError:
                continue
        texts.extend(ch_texts)
    else:
        notes.append("逐章大纲：没查到 %s —— “大纲里的人/地”这一项只查了整体大纲"
                     % CHAPTER_OUTLINE_REL)

    if not known_persons and not known_places:
        notes.append("大纲反查：设定集里没有角色/地点条目 —— 无法判断“大纲里的人地是否在设定里”")
    else:
        _check_persons(ch_texts, known_persons, findings)
        _check_places(texts, known_places, known_persons, findings)

    # ---- 4. 卷弧断档 ----
    _audit_volumes(root, chapters, findings, notes)


def _known_names(setting):
    persons, places = set(), set()
    if not isinstance(setting, dict):
        return persons, places
    try:
        from utils.setting_schema import base_name
    except Exception:                                          # noqa: BLE001
        base_name = None

    for it in (setting.get("characters") or []):
        if not isinstance(it, dict):
            continue
        name = str(it.get("name") or "").strip()
        if not name:
            continue
        persons.add(name)
        if base_name is not None:
            try:
                persons.add(base_name(name))
            except Exception:                                  # noqa: BLE001
                pass
    for group, it in _world_items(setting.get("world")):
        name = str(it.get("name") or "").strip()
        if not name:
            continue
        if group in ("locations", "places", "地点"):
            places.add(name)
        else:
            places.add(name)      # 势力/物品/体系也当地名候选，避免“真名被报成野名”
    return persons, places


def _check_persons(ch_texts, known_persons, findings):
    """章大纲“涉及角色”里点了名、设定集里没有的人。"""
    if not ch_texts:
        return
    try:
        from stage3_chapter_outline import field_value
    except Exception:                                          # noqa: BLE001
        return
    split_re = re.compile(r"[、，,;；/\s（）()【】\[\]]+")
    for stem, rel, text in ch_texts:
        raw = field_value(text, "涉及角色") or ""
        if not raw:
            continue
        for token in split_re.split(raw):
            token = token.strip("。．.·:：-—")
            if len(token) < 2 or token in GENERIC_PERSONS:
                continue
            if _is_known(token, known_persons):
                continue
            findings.append(_finding(
                "outline", WARN, rel, "第 %s 章 涉及角色" % stem,
                _line_with(text, raw[:20]) or ("涉及角色：%s" % raw[:100]),
                "“%s”在设定集里没有对应条目（词面反查，疑似）" % token,
                "要么在设定集补这条，要么改章大纲用已有角色（以你判断为准）",
                "outline.unknown_person"))


def _check_places(texts, known_places, known_persons, findings):
    """按后缀从大纲里捕地名，反查设定集。"""
    if not known_places:
        return
    for label, rel, text in texts:
        seen = set()
        for m in PLACE_RE.finditer(text or ""):
            # 后缀本身是地名的一部分（“青石城”的“城”），不能丢
            word = _strip_lead(m.group(1) + m.group(2))
            if len(word) < 2 or word in seen or word in GENERIC_PLACES:
                continue
            seen.add(word)
            if _is_known(word, known_places) or _is_known(word, known_persons):
                continue
            findings.append(_finding(
                "outline", WARN, rel, label,
                _line_with(text, word),
                "“%s”像地名，但设定集的地名里没有它（按后缀推断，疑似）" % word,
                "确认：是设定里漏了就补；只是泛指就忽略这一条",
                "outline.unknown_place"))


def _strip_lead(word):
    """剥掉粘在地名前的话（“回到青石城” → “青石城”，“传信到陌上城” → “陌上城”）。

    为什么从**最后一个**介词/趋向字后面切：中文没有词边界，正则只能从左往右抓，
    抓到的是“动词短语 + 地名”。切在最后一个介词后面，既保住“自在城”这种名字，
    也能剥掉“传信到”这种前缀（前缀长度 ≥2 才切）。
    """
    s = str(word or "")
    cut = max([s.rfind(ch) for ch in SEVER_CHARS] or [-1])
    if cut >= 2 and cut < len(s) - 1:
        s = s[cut + 1:]
    while len(s) > 1 and s[0] in LEAD_CHARS:
        s = s[1:]
    return s


def _is_known(word, known):
    """词面命中：完全一致，或任一方包含另一方（“青云城” ⊂ “青云城旧址”）。"""
    w = _clean(word)
    if not w:
        return True
    for k in known:
        kk = _clean(k)
        if not kk:
            continue
        if kk == w or kk in w or w in kk:
            return True
    return False


def _audit_volumes(root, chapters, findings, notes):
    p = Path(root) / VOLUME_PLAN_REL
    if not p.is_file():
        notes.append("卷弧：没查到 %s —— 断档无从判断（不当作通过）" % VOLUME_PLAN_REL)
        return
    try:
        plan = json.loads(p.read_text(encoding="utf-8"))
        vols = plan.get("volumes") if isinstance(plan, dict) else None
    except Exception as exc:                                   # noqa: BLE001
        findings.append(_finding("outline", WARN, VOLUME_PLAN_REL, "（整份文件）",
                                 str(exc)[:120], "卷弧计划解析失败",
                                 "修 JSON 或重跑卷规划", "outline.volume_parse"))
        return
    if not isinstance(vols, dict) or not vols:
        notes.append("卷弧：%s 里没有卷数据 —— 断档无从判断（不当作通过）"
                     % VOLUME_PLAN_REL)
        return

    ranges = []
    for key, info in vols.items():
        if not isinstance(info, dict):
            continue
        try:
            start = int(info.get("start"))
            end = int(info.get("end"))
        except (TypeError, ValueError):
            continue
        ranges.append((int(key), start, end))
    ranges.sort()
    if not ranges:
        notes.append("卷弧：%s 里没有可解析的 start/end —— 断档无从判断"
                     % VOLUME_PLAN_REL)
        return
    for (v1, _s1, e1), (v2, s2, _e2) in zip(ranges, ranges[1:]):
        if s2 > e1 + 1:
            findings.append(_finding(
                "outline", ERROR, VOLUME_PLAN_REL, "第 %d 卷 / 第 %d 卷" % (v1, v2),
                "第 %d 卷覆盖到第 %d 章，第 %d 卷从第 %d 章开始" % (v1, e1, v2, s2),
                "卷弧断档：第 %d–%d 章没有卷纲（写作阶段会缺卷级上下文）"
                % (e1 + 1, s2 - 1),
                "补中间那一卷，或调整相邻卷的范围", "outline.volume_gap"))
        elif s2 <= e1:
            findings.append(_finding(
                "outline", ERROR, VOLUME_PLAN_REL, "第 %d 卷 / 第 %d 卷" % (v1, v2),
                "第 %d 卷覆盖到第 %d 章，第 %d 卷从第 %d 章开始" % (v1, e1, v2, s2),
                "卷弧重叠：第 %d–%d 章同时属于两卷" % (s2, e1),
                "改范围，让卷与卷首尾相接", "outline.volume_overlap"))
    if chapters:
        last_v, last_start, last_end = ranges[-1]
        if last_end < chapters:
            findings.append(_finding(
                "outline", ERROR, VOLUME_PLAN_REL, "第 %d 卷" % last_v,
                "最后一卷到第 %d 章，book.chapters = %d" % (last_end, chapters),
                "卷弧没盖满全书：第 %d–%d 章没有卷纲" % (last_end + 1, chapters),
                "补最后一卷，或改 book.chapters", "outline.volume_tail"))


# ---------------------------------------------------------------- 汇总

def collect(root="."):
    """跑完所有检查，返回结构化结果。"""
    root = Path(root)
    findings, notes = [], []
    setting = _audit_setting(root, findings, notes)
    _audit_cross_file(root, setting, findings, notes)
    _audit_outline(root, setting, findings, notes)

    counts = {ERROR: 0, WARN: 0, INFO: 0}
    for f in findings:
        counts[f["severity"]] = counts.get(f["severity"], 0) + 1

    if counts[ERROR]:
        summary = ("%d 处硬矛盾（%d 处要看一眼，%d 处没东西可查）—— "
                   "逐条都带文件 + 条目 + 原句"
                   % (counts[ERROR], counts[WARN], len(notes)))
    elif counts[WARN]:
        summary = ("没有硬矛盾；%d 处需要人看一眼，%d 处没东西可查 "
                   "（没查到 ≠ 通过）" % (counts[WARN], len(notes)))
    else:
        summary = ("这套设定集与大纲在词面上没查出矛盾；%d 处没东西可查 "
                   "（空 ≠ 通过，缺的部分在这里明说）" % len(notes))

    return {
        "ok": not counts[ERROR],
        "root": str(root),
        "findings": findings,
        "counts": counts,
        "notes": notes,
        "summary": summary,
    }


SEV_LABEL = {ERROR: "硬矛盾", WARN: "要看一眼", INFO: "提示"}


def render_report(d):
    """人读报告：每条命中“文件 + 条目 + 原句”，没查到的明说没查到。"""
    lines = ["[doc-audit] 设定集 + 大纲体检 · %s" % d.get("root", "")]
    findings = d.get("findings") or []
    if findings:
        for f in findings:
            lines.append("")
            lines.append("[%s] %s · %s"
                         % (SEV_LABEL.get(f["severity"], f["severity"]),
                            f["file"], f["entry"]))
            if f.get("quote"):
                lines.append("   原句：%s" % f["quote"])
            lines.append("   问题：%s" % f["detail"])
            if f.get("fix"):
                lines.append("   怎么改：%s" % f["fix"])
    else:
        lines.append("")
        lines.append("  没查到（0 处命中）—— 这不等于“没问题”：只比了词面，"
                     "语义级冲突这条线刻意不做；没东西可查的部分见下一节。")

    notes = d.get("notes") or []
    lines.append("")
    if notes:
        lines.append("没查到 / 判不了（%d 处）：" % len(notes))
        for n in notes:
            lines.append("  · %s" % n)
    else:
        lines.append("没查到 / 判不了：无 —— 设定集、素材卡、整体大纲、逐章大纲、卷弧都查过了")
    lines.append("")
    lines.append("总结：%s" % d.get("summary", ""))
    return "\n".join(lines)
