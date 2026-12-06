# -*- coding: utf-8 -*-
"""考据问答：只回答“这本书里到底写没写过”，每条结论带出处，没写就明说没写。

## 要治的病

作者原话（2026-12-06）：

> “我现在在绒花墨坊问‘灯枢堂的专属移动战舰叫什么？是什么时候首次被提及的？
> 原作中有没有记载过交付日期？’，它大概会炸，而且在小说里都是乱写的，会和既往设定冲突。”

病根是**没有一条“只从本书取证”的通道**：模型被问到一个书上没写的东西时，
最自然的反应是编一个听起来合理的答案，而编出来的名字/日期会立刻和设定冲突。

## 判据（三档互斥，全部可复算）

| 结论 | 意思 |
|---|---|
| `grounded` | 至少一条子问题在本书文本里找到了原句 |
| `no_evidence` | 书里有这个对象，但问的那件事**一个字都没写** |
| `not_found` | 全书（设定集 + 素材卡 + 口径表 + 正文）都没有这个对象 |
| `partial` | 子问题里有找到的、也有没写的（逐条分别标） |

- 每条证据都必须带 **文件 / 章 / 行 / 原句**；
- “没记载”就写“没记载”，并提供**相近名字**作为线索，同时明说“不要拿相近的名字代替”；
- 三条来源分列：设定集条目 / 口径表（glossary）/ 正文三层稿（refined > checked > raw 取当前稿）。

## 边界（如实声明）

- **词面匹配**：同义改写、代词指代（“它”“那艘船”）不追 → 会漏，宁可漏也不编；
- “首次提及”= 按章号 + 行号最早的一处；同一章有多层稿时只认当前稿，不重复计数；
- 不联网、不调模型、不写任何文件。
"""

from __future__ import annotations

import json
import re
from pathlib import Path

SETTING_REL = "data/setting/setting.json"
MATERIALS_REL = "materials/raw"

#: 当前稿优先（与编辑器“当前稿”、`world_rules.pick_chapter_file` 同序）
LAYER_DIRS = ("data/chapters/refined", "data/chapters/checked", "data/chapters/raw")

GROUNDED, NO_EVIDENCE, NOT_FOUND, PARTIAL = "grounded", "no_evidence", "not_found", "partial"
#: 工作区里根本没有这本书（无正文 + 无设定集）—— 与“书里没写”是两件事
NO_BOOK = "no_book"

# ---------------------------------------------------------------- 问句解析

#: 子问题类型：先判“有没有记载”（存在疑问句），再判名字，再判时间。
#: ⚠️ 顺序是实测定的：`有没有记载过交付日期` 里既有“有没有”也有“日期”，
#: 它问的是**有没有**，不是“什么时候”——第一版把“日期”当时间标记，
#: 于是这类问题被答成“首次出现在第 N 章”，答非所问。
TYPE_MARKERS = (
    ("exist", ("有没有", "是否", "记载过", "记载", "提到过", "提到",
               "出现过", "写过", "有记录", "记录过")),
    ("name", ("叫什么", "什么名字", "名字是", "叫什么名字", "称作", "叫做", "称为",
              "叫啥", "代号", "名字叫什么", "怎么称呼")),
    ("date", ("什么时候", "何时", "哪天", "哪一年", "哪年", "几月", "几日",
              "首次", "第一次", "日期", "年份")),
)

#: 问句里的功能词/问法词：抽关键词时先剔掉（不剔就会把“什么”“有没有”当内容词）
STOP_PHRASES = (
    "请问", "帮我", "查一下", "能不能", "可以", "告诉我", "我想知道",
    "原作中", "原作里", "原文中", "原文里", "书中", "书里", "小说中", "小说里",
    "这本书", "本书", "是不是", "有没有", "是否有", "记载过", "记录过", "写过",
    "提到过", "出现过", "什么时候", "首次", "第一次", "被提及", "提及", "提到",
    "名字", "叫什么", "称作", "叫做", "称为", "叫什么名字", "怎么称呼", "代号",
    "是否", "记载", "记录", "出现", "曾经", "到底", "究竟", "大概", "是不是",
    "何时", "哪天", "哪一年", "哪年", "几月", "几日", "日期", "时间", "年份",
)
STOP_CHARS = set("的了吗呢吧啊呀么？?。，,、；;：:！!“”‘’()（）【】[]空格")
#: 抽关键词时额外剔掉的虚词（它们会把“专属移动战舰”切碎）
STOP_WORDS = {"这个", "那个", "它的", "他有", "她有", "以及", "还有", "其中", "关于",
              "里面", "中", "里", "和", "与", "及", "在", "对", "为", "是", "有"}

#: 提问里常见但**不算实体名**的词
GENERIC_WORDS = {"主角", "配角", "反派", "作者", "读者", "故事", "情节", "设定",
                 "这个世界", "战场", "战争", "名字", "原作", "正文", "版本"}


def _clauses(question):
    """按标点切子问题（保留原顺序）。"""
    parts = re.split(r"[？?。；;\n]+", str(question or ""))
    return [p.strip() for p in parts if p.strip()]


def _clean_text(s):
    for ph in STOP_PHRASES:
        s = s.replace(ph, " ")
    for ch in STOP_CHARS:
        s = s.replace(ch, " ")
    for w in STOP_WORDS:
        s = s.replace(w, " ")
    return re.sub(r"\s+", " ", s).strip()


def _exist_attrs(clause, subject):
    """“有没有记载过 X”里真正被问的是 **X**（标记词后面那一段）。

    不这么切的话，“灯枢堂的专属移动战舰有没有记载过交付日期”会把“战舰”也算进
    待查关键词 —— 于是只要正文写过“战舰”就判“有记载”，而问的是交付日期。
    """
    marks = [m for kind, ms in TYPE_MARKERS if kind == "exist" for m in ms]
    pos = min((clause.find(m) for m in marks if m in clause), default=-1)
    if pos >= 0:
        tail = clause[pos:]
        for m in marks:
            tail = tail.replace(m, " ")
        toks = _attr_tokens(tail, subject)
        if toks:
            return toks
        return _attr_tokens(clause[:pos], subject)
    return _attr_tokens(clause, subject)


def _type_of(clause):
    for kind, markers in TYPE_MARKERS:
        if any(m in clause for m in markers):
            return kind
    return "general"


def _attr_tokens(clause, subject):
    """子问题里除对象名之外的实词（含整段与 2-gram）。

    `灯枢堂的专属移动战舰叫什么` → subject=灯枢堂 时得到
    ["专属移动战舰", "专属", "属移", "移动", "动战", "战舰"]。
    整段优先用于精确命中，2-gram 用于兜底。
    """
    s = clause
    if subject:
        s = s.replace(subject, " ")
    s = _clean_text(s)
    chunks = [c for c in re.split(r"[\s]+", s) if c]
    out = []
    for c in chunks:
        if len(c) < 2 or c in GENERIC_WORDS:
            continue
        out.append(c)
        for i in range(len(c) - 1):
            out.append(c[i:i + 2])
    # 去重保序
    seen, uniq = set(), []
    for t in out:
        if t not in seen:
            seen.add(t)
            uniq.append(t)
    return uniq[:24]


# ---------------------------------------------------------------- 资料装载

def _load_setting(root):
    p = Path(root) / SETTING_REL
    if not p.is_file():
        return None, "文件不存在"
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception as exc:                                   # noqa: BLE001
        return None, "解析失败（%s）" % exc
    return (data if isinstance(data, dict) else None), ("" if isinstance(data, dict) else "顶层不是对象")


def _iter_setting_items(setting):
    """设定集里所有带名字的条目：(kind, 名字, 条目 dict)。"""
    if not isinstance(setting, dict):
        return
    chars = setting.get("characters")
    if isinstance(chars, list):
        for it in chars:
            if isinstance(it, dict) and it.get("name"):
                yield "character", str(it["name"]).strip(), it
    world = setting.get("world")
    groups = []
    if isinstance(world, dict):
        groups = list(world.items())
    elif isinstance(world, list):
        groups = [("world", world)]
    for key, val in groups:
        if isinstance(val, list):
            for it in val:
                if isinstance(it, dict) and it.get("name"):
                    yield str(key), str(it["name"]).strip(), it


def _entry_quote(kind, item):
    """条目的“原句”：优先 desc/snippet，其次 traits，最后名字本身。"""
    for k in ("desc", "description", "snippet", "summary", "note", "说明", "描述"):
        v = item.get(k)
        if v and str(v).strip():
            return str(v).strip()[:160]
    traits = item.get("traits") or item.get("tags")
    if isinstance(traits, list) and traits:
        return "、".join(str(t) for t in traits)[:160]
    return "（条目只有名字，没有描述）"


def _chapter_files(root):
    """当前稿逐章：[{chapter, rel, text}]（同一章只取最靠前那一层）。"""
    root = Path(root)
    seen = {}
    for rel in LAYER_DIRS:
        d = root / rel
        if not d.is_dir():
            continue
        for f in sorted(d.glob("*.md")):
            m = re.match(r"^(\d+)$", f.stem)
            if not m:
                continue
            n = int(m.group(1))
            if n in seen:
                continue
            try:
                text = f.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            seen[n] = {"chapter": n, "rel": ("%s/%s" % (rel, f.name)),
                       "text": text}
    return [seen[n] for n in sorted(seen)]


def _known_names(root, setting):
    """全书已知专名：设定集条目 + 素材卡 + 口径表术语。"""
    names = {}

    def add(name, kind, where, quote):
        name = str(name or "").strip()
        if len(name) < 2:
            return
        names.setdefault(name, []).append({"kind": kind, "where": where, "quote": quote})

    try:
        from utils.setting_schema import base_name
    except Exception:                                          # noqa: BLE001
        base_name = None

    for kind, name, item in _iter_setting_items(setting):
        add(name, kind, SETTING_REL, _entry_quote(kind, item))
        if base_name is not None:
            try:
                alias = base_name(name)
            except Exception:                                  # noqa: BLE001
                alias = ""
            if alias and alias != name:
                add(alias, kind, SETTING_REL + "（去括号别名）", _entry_quote(kind, item))

    try:
        from utils.material_state import collect_cards
        for card in collect_cards(str(Path(root) / MATERIALS_REL)):
            flds = card.get("fields") or {}
            desc = "；".join("%s：%s" % (k, v) for k, v in list(flds.items())[:4])
            add(card.get("name"), "material/" + str(card.get("kind") or ""),
                "%s/%s" % (MATERIALS_REL, card.get("file") or ""), desc[:160])
    except Exception:                                          # noqa: BLE001
        pass

    try:
        from utils.glossary import load as load_glossary
        for t in (load_glossary(root).get("terms") or []):
            if isinstance(t, dict) and t.get("term"):
                add(t["term"], "glossary", "data/setting/glossary.yaml",
                    str(t.get("value") or "")[:160])
    except Exception:                                          # noqa: BLE001
        pass

    return names


# ---------------------------------------------------------------- 取证

def _mentions(chapters, aliases, attrs=None, need_attr=False):
    """正文里提到对象的每一行；need_attr=True 时还要求同行出现 attrs 之一。"""
    hits = []
    for ch in chapters:
        for i, line in enumerate(ch["text"].splitlines(), 1):
            s = line.strip()
            if not s:
                continue
            if not any(a and a in s for a in aliases):
                continue
            matched_attrs = [t for t in (attrs or []) if t in s]
            if need_attr and not matched_attrs:
                continue
            hits.append({"chapter": ch["chapter"], "line": i, "file": ch["rel"],
                         "quote": s[:200], "attr": matched_attrs})
    return hits


def _attr_only_mentions(chapters, attrs, exclude_aliases):
    """只出现关键词、没和对象同句的行（用来回答“提到过但说的不是它”）。"""
    out = []
    for ch in chapters:
        for i, line in enumerate(ch["text"].splitlines(), 1):
            s = line.strip()
            if not s:
                continue
            if any(a and a in s for a in exclude_aliases):
                continue
            hit = [t for t in (attrs or []) if t in s]
            if hit:
                out.append({"chapter": ch["chapter"], "line": i, "file": ch["rel"],
                            "quote": s[:200], "attr": hit})
    return out


def _name_candidates(hits):
    """从命中行里找“叫出名字”的写法：名为X / 叫做X / 称作X / “X”号。

    ⚠️ 不要把裸 `号…` 当名字标记（第一版这么写，从“…号战舰首次下水，交付日期定在秋分”
    里抓出“战舰首次下水”当名字）。只认显式的“名为/叫做/称作/称为/代号为”与引号号名。
    """
    pats = [
        re.compile(r"(?:名为|名叫|叫做|称作|称为|代号为|代号是)\s*[“\"“]?([\u4e00-\u9fa5A-Za-z0-9·]{2,12})[”\"”]?"),
        re.compile(r"[“\"]([\u4e00-\u9fa5A-Za-z0-9·]{2,12})[”\"]\s*[号舰船]"),
        # 2026-12-06：素材卡里更常见的写法是“叫灰隼号”（口语“叫”，不带“做/作”）。
        # 只认“叫 X 号/舰/船”，避免把“这叫什么事”当成名字。
        re.compile(r"叫\s*([\u4e00-\u9fa5A-Za-z0-9·]{2,10}[号舰船])"),
    ]
    bad = re.compile(r"(战舰|船队|下水|交付|首次|港口|码头)")
    out = []
    for h in hits:
        for p in pats:
            for m in p.finditer(h["quote"]):
                cand = m.group(1).strip()
                if not cand or cand in ("这个", "那个", "什么", "名字") or bad.search(cand):
                    continue
                out.append({"name": cand, "chapter": h.get("chapter"),
                            "line": h["line"], "quote": h["quote"],
                            "kind": h.get("kind"), "label": h.get("label")})
    seen, uniq = set(), []
    for c in out:
        if c["name"] in seen:
            continue
        seen.add(c["name"])
        uniq.append(c)
    return uniq


def _year_tokens(text):
    return re.findall(r"(?:第\s*)?\d+\s*(?:年|月|日|天)", text or "")


# ---------------------------------------------------------------- 主入口

def _book_name(root):
    """工作区当前书名（读 config/project.yaml；读不到就返回空串，不猜）。"""
    try:
        from utils.config_io import load_config_yaml
        proj = load_config_yaml(str(Path(root) / "config" / "project.yaml"), default={}) or {}
        return str(((proj.get("book") or {}).get("name") or "")).strip()
    except Exception:                                          # noqa: BLE001
        return ""


def ask(question, root=".", max_mentions=12):
    """回答一个“这本书里写没写过”的问题。返回结构化结果（见模块顶部判据）。"""
    root = Path(root)
    question = str(question or "").strip()
    setting, setting_err = _load_setting(root)
    names = _known_names(root, setting)
    chapters = _chapter_files(root)
    # 2026-12-06（作者："工作区没有书才是开工常态"）：素材卡 / 碎片 / 设定库也算取证源。
    from utils import canon_sources as _cs
    docs = _cs.doc_sources(root)
    src_info = _cs.has_any_source(root)

    # ---- 1. 认对象：问题里出现的已知专名（取最长的一批）----
    known_in_q = [n for n in names if n in question]
    known_in_q.sort(key=len, reverse=True)
    subject = known_in_q[0] if known_in_q else ""
    aliases = [subject] if subject else []
    for n in known_in_q[1:]:
        if n and n not in aliases and len(n) >= 2 and (subject in n or n in subject):
            aliases.append(n)

    if not subject:
        # 没认出来：取问句里第一个非虚词片段当候选对象（只是“你以为的对象”）
        cand = _clean_text(_clauses(question)[0] if _clauses(question) else question)
        subject = (cand.split(" ")[0] if cand else "")[:12]
        aliases = [subject] if subject else []

    # ---- 2. 逐个子问题取证 ----
    asks = []
    carry = []          # 上一个子问题里问的那个“东西”（“它”的指代）
    for clause in (_clauses(question) or [question]):
        kind = _type_of(clause)
        attrs = _exist_attrs(clause, subject) if kind == "exist" else _attr_tokens(clause, subject)
        # “是什么时候首次被提及的”这类省略主语的追问：沿用上一条问的是什么
        if not attrs and carry:
            attrs = list(carry)
        elif attrs and kind != "exist":
            carry = list(attrs)
        strict = _mentions(chapters, aliases, attrs, need_attr=True) if attrs else []
        doc_strict = _cs.scan_docs(docs, aliases, attrs, need_attr=True) if attrs else []
        hits = strict if kind in ("name", "exist") else _mentions(chapters, aliases)
        if not hits:
            hits = doc_strict if attrs else _cs.scan_docs(docs, aliases)
        loose = [] if kind == "name" else (_mentions(chapters, aliases)
                                            or _cs.scan_docs(docs, aliases))
        asks.append({"clause": clause, "kind": kind, "attrs": attrs,
                     "hits": hits, "strict_hits": strict, "loose_mentions": loose})

    chapter_mentions = _mentions(chapters, aliases)
    doc_mentions = _cs.scan_docs(docs, aliases)
    all_mentions = chapter_mentions + doc_mentions
    first = None
    if all_mentions:
        # “首次提及”优先正文；没有正文时退回素材/库的第一处（并标明出处）
        first = (chapter_mentions or doc_mentions)[0]

    # ---- 3. 设定集 / 口径表里的条目 ----
    setting_hits = names.get(subject, []) if subject else []

    # ---- 4. 逐条给结论 ----
    findings = []
    any_found = False
    for a in asks:
        kind, attrs, hits = a["kind"], a["attrs"], a["hits"]
        item = {"clause": a["clause"], "type": kind, "evidence": [], "status": NO_EVIDENCE,
                "answer": "", "note": ""}
        if kind == "name":
            cands = _name_candidates(hits)
            if cands:
                item["status"] = GROUNDED
                item["answer"] = "原文写了名字：%s" % "、".join(c["name"] for c in cands[:3])
                item["evidence"] = [{k: c.get(k) for k in
                                     ("chapter", "line", "quote", "kind", "label")}
                                    for c in cands[:3]]
            elif hits:
                item["answer"] = ("原文**提到过**这个东西（%d 处），但没写它的名字" % len(hits))
                item["evidence"] = hits[:3]
                item["note"] = "要给它起名字是创作决定：起了就得在设定集登记，别留在正文里只此一处。"
            else:
                loose = _mentions(chapters, [t for t in attrs if len(t) >= 2])
                if loose:
                    item["answer"] = ("问的那个东西（%s）在原文里有 %d 处相关句子，但都不是“%s 的”。"
                                      % ("/".join(attrs[:2]) or "它", len(loose), subject))
                    item["evidence"] = loose[:3]
                    item["note"] = "这些句子可能说的是另一件同名物体，别直接当成答案。"
                else:
                    item["answer"] = "没记载：原文没写它叫什么，也没写过这个东西。"
        elif kind == "date":
            # 先认“这一问所指的东西”出现过的那几处（strict），再退回对象整体
            pool = a.get("strict_hits") or hits or a["loose_mentions"] or all_mentions
            if pool:
                item["status"] = GROUNDED
                item["evidence"] = pool[:3]
                years = []
                for h in pool[:5]:
                    years += _year_tokens(h["quote"])
                # “首次提及”= 这一问所指的东西里最早出现的那一处（不是对象整体最早一处：
                # “灯枢堂的移动战舰”第一次出现是第 2 章，而“灯枢堂”第 1 章就出现了）
                earliest = pool[0]
                item["answer"] = ("首次出现在第 %d 章（第 %d 行）"
                                  % (earliest["chapter"], earliest["line"]))
                if years:
                    item["answer"] += "；文中出现的时间点：%s（这是叙述里的用词，不等于设定里的年份）" % "、".join(dict.fromkeys(years))
                item["note"] = "“首次提及”按章号+行号排序，不是按故事内时间排序。"
            else:
                item["answer"] = "没记载：原文一次都没提到%s。" % (subject or "它")
        elif kind == "exist":
            if hits:
                item["status"] = GROUNDED
                item["answer"] = "有记载（%d 处同句提到%s）" % (len(hits), "/".join(attrs[:2]) or "该信息")
                item["evidence"] = hits[:3]
            else:
                other = _attr_only_mentions(chapters, attrs, aliases)
                item["answer"] = ("没记载：“%s”在全书里没有和%s同句出现过。"
                                  % ("/".join(attrs[:2]) or "这件事", subject or "它"))
                if other:
                    item["note"] = ("不过文中另有 %d 处出现“%s”字样（与本对象无关），"
                                    "例如第 %d 章：“%s”"
                                    % (len(other), "/".join(attrs[:2]),
                                       other[0]["chapter"], other[0]["quote"][:40]))
        else:  # general
            if all_mentions:
                item["status"] = GROUNDED
                item["answer"] = "全书提到 %d 处，首次在第 %d 章第 %d 行。" % (
                    len(all_mentions), first["chapter"], first["line"])
                item["evidence"] = all_mentions[:3]
            else:
                item["answer"] = "没查到：全书正文没有出现%s。" % (subject or "它")
        any_found = any_found or item["status"] == GROUNDED
        findings.append(item)

    # ---- 5. 总判定 ----
    # 2026-12-06（作者实测打回）：“全书没有这个对象”这句在**空工作区**里是误导 ——
    # 它读起来像“这本书没写这个人”，实际是“这台机器上根本没有这本书”。
    # 所以先单独判 no_book：正文与设定集都没有时，直接说“没东西可查 + 你可能开错工作区”。
    has_setting = bool(setting_hits) or bool(setting)
    _src_bits = []
    if src_info.get("text"):
        _src_bits.append("正文")
    if has_setting:
        _src_bits.append("设定集")
    if src_info.get("materials"):
        _src_bits.append("素材卡 %d" % src_info["materials"])
    if src_info.get("vault"):
        _src_bits.append("设定库 %d 篇" % src_info["vault"])
    if not chapters and not has_setting and not docs:
        verdict = NO_BOOK
        headline = ("这个工作区里没有正文、没有设定集、也没有素材卡和设定库 —— "
                    "先放素材（materials/raw）或配好设定库，再来问。")
    elif not chapters and not setting_hits:
        verdict = NO_EVIDENCE
        headline = ("只有设定集、没有正文：这件事在设定集里也没有 —— 正文是空的，问“书里写过什么”还查不了。")
    elif not all_mentions and not setting_hits:
        verdict = NOT_FOUND
        headline = ("查过 %s，都没有“%s”。"
                    % ("、".join(_src_bits) or "（无来源）", subject or "它"))
    elif any_found:
        verdict = PARTIAL if any(f["status"] != GROUNDED for f in findings) else GROUNDED
        headline = ("查到 %d/%d 条；其余在原文里没写。" %
                    (sum(1 for f in findings if f["status"] == GROUNDED), len(findings)))
    else:
        verdict = NO_EVIDENCE
        headline = ("书里有“%s”，但问的这件事一个字都没写。" % (subject or "它"))

    # ---- 6. 相近名字（只作线索，明确禁止替换）----
    suggestions = []
    if verdict == NOT_FOUND and subject:
        try:
            from utils.lookup import search as lookup_search
            for h in lookup_search(subject, limit=5, root=str(root)):
                suggestions.append({"name": h.get("name"), "kind": h.get("kind"),
                                    "why": "名字相近"})
        except Exception:                                      # noqa: BLE001
            pass

    notes = []
    if setting_err and setting is None:
        notes.append("设定集读不到（%s）：只能按正文与素材卡判断。" % setting_err)
    if not chapters:
        notes.append("没有正文（data/chapters/refined|checked|raw 都是空的）：只能按设定集判断。")
    if subject and not setting_hits:
        notes.append("“%s”在设定集/素材卡/口径表里都没有条目 —— 若正文在用，说明这个专名还没进正典。"
                     % subject)
    if subject and all_mentions and not setting_hits:
        notes.append("正文已出现 %d 次，但设定集里没有它：这正是“写着写着就冒出个新东西”的典型，"
                     "要么补进设定集，要么改掉。" % len(all_mentions))

    return {
        "ok": True,
        "question": question,
        "verdict": verdict,
        "headline": headline,
        "subject": subject,
        "aliases": aliases,
        # 2026-12-06（作者实测打回）：界面必须回答“你现在查的是哪本书、哪个工作区” ——
        # 空工作区里查不到东西时，用户第一反应是“这功能是废物”，其实只是开错了项目。
        "root": str(root),
        "book": _book_name(root),
        "has_text": bool(chapters),
        "has_setting": has_setting,
        "sources": src_info,
        "setting_entries": setting_hits,
        "findings": findings,
        "first_mention": first,
        "mention_count": len(all_mentions),
        "chapters_scanned": len(chapters),
        "suggestions": suggestions,
        "notes": notes,
        "rule": "只答本书文本里有的；没写就说没写。不要用相近名字、常识或“合理推测”补答案。",
    }


VERDICT_LABEL = {
    GROUNDED: "有记载",
    PARTIAL: "部分有、部分没写",
    NO_EVIDENCE: "书里有这个对象，但这件事实没写",
    NOT_FOUND: "全书没有这个对象",
    NO_BOOK: "这个工作区里没有这本书",
}


# ---------------------------------------------------------------- 正文专名对账

#: 专名后缀（地名 + 组织 + 器物）。判据与 `doc_audit` 的地点判定同源，另外补组织/器物。
NAME_SUFFIXES = (
    "平原", "荒野", "要塞", "港口", "码头", "密林", "洞窟", "战舰", "飞舟", "机关",
    "城", "镇", "村", "寨", "山", "岭", "峰", "谷", "河", "江", "湖", "海", "岛",
    "港", "关", "寺", "塔", "楼", "宫", "殿", "府", "坊", "巷", "街", "林", "洞",
    "渡", "桥", "州", "郡", "堂", "会", "馆", "阁", "斋", "号", "社", "司", "局",
    "署", "院", "军", "队", "团", "帮", "盟", "派", "宗", "教", "舰", "船", "舟",
)
NAME_RE = re.compile(r"([\u4e00-\u9fa5]{2,6}?)(%s)" % "|".join(NAME_SUFFIXES))
#: 引号名 + 紧跟的“号”（“灰隼”号 → 灰隼号）
QUOTED_RE = re.compile(r"[“\"]([\u4e00-\u9fa5A-Za-z0-9·]{2,10})[”\"]\s*(号)?")


def _strip_lead_name(word):
    try:
        from utils.doc_audit import _strip_lead
        return _strip_lead(word)
    except Exception:                                          # noqa: BLE001
        return str(word or "")


def entity_drift(root=".", chapter=None):
    """正文里出现、设定集里没有的专名（疑似“写着写着冒出来的新东西”）。

    为什么只报“疑似”：中文没有词边界，人名没法靠正则稳定识别；这里抓的是
    **有后缀的名词**（城/山/堂/会/舰/号…）和**引号名**，命中的都是可核对的字面。
    已知专名来自设定集 + 素材卡 + 口径表（与 `ask()` 同一份 `_known_names`）。

    返回 `{ok, verdict, chapters_scanned, checked_names, found:[...], notes:[...]}`。
    """
    root = Path(root)
    setting, setting_err = _load_setting(root)
    names = _known_names(root, setting)
    known = set(names.keys())

    chapters = _chapter_files(root)
    if chapter:
        chapters = [c for c in chapters if c["chapter"] == int(chapter)]

    notes = []
    if not chapters:
        notes.append("没有正文可扫（data/chapters 下没有稿）。")
    setting_count = len(setting.keys()) if isinstance(setting, dict) else 0
    if setting_count == 0 and not names:
        notes.append("设定集是空的：这里报出来的“未登记”没有参考价值，先去跑阶段 1。")

    try:
        from utils.doc_audit import GENERIC_PLACES
    except Exception:                                          # noqa: BLE001
        GENERIC_PLACES = set()
    generic = set(GENERIC_PLACES) | {"战舰", "船队", "码头", "港口", "城墙", "城门",
                                     "巷口", "楼里", "门外", "府上", "堂里"}
    #: 名字里带这些词 = 是通用物件/场景描述，不是专名（“号战舰”“旧船队”）
    generic_parts = ("战舰", "船队", "码头", "港口", "城墙", "城门", "号战", "号船")

    found = {}
    for ch in chapters:
        for i, line in enumerate(ch["text"].splitlines(), 1):
            s = line.strip()
            if not s:
                continue
            cands = []
            for m in NAME_RE.finditer(s):
                cands.append(_strip_lead_name(m.group(1) + m.group(2)))
            for m in QUOTED_RE.finditer(s):
                cands.append(m.group(1).strip() + (m.group(2) or ""))
            for name in cands:
                name = (name or "").strip()
                if len(name) < 2 or len(name) > 12:
                    continue
                if name in generic or name in known:
                    continue
                if any(p in name for p in generic_parts):
                    continue
                slot = found.setdefault(name, {"name": name, "count": 0,
                                               "first": {"chapter": ch["chapter"],
                                                         "line": i, "file": ch["rel"],
                                                         "quote": s[:160]}})
                slot["count"] += 1

    items = sorted(found.values(), key=lambda x: (x["first"]["chapter"], x["first"]["line"]))
    verdict = "clean" if not items else "unregistered"
    if not chapters:
        verdict = "no_text"

    return {
        "ok": True,
        "verdict": verdict,
        "chapters_scanned": len(chapters),
        "checked_names": len(known),
        "found": items[:80],
        "found_total": len(items),
        "setting_error": setting_err,
        "notes": notes,
        "rule": "词面推断（带后缀的名词 + 引号名），只报不改；进不进设定集由作者定。",
    }


def render_entity_drift(d):
    """人读版：先给结论，再逐条“名字 + 首次出现的章/行 + 原句”。"""
    d = d or {}
    lines = ["[entities] 正文专名对账 · 扫了 %d 章（设定/素材/口径里共有 %d 个已知专名）"
             % (d.get("chapters_scanned", 0), d.get("checked_names", 0))]
    verdict = d.get("verdict")
    if verdict == "no_text":
        lines.append("结论：没查到正文 —— 没东西可对（不当作通过）。")
    elif verdict == "clean":
        lines.append("结论：没查到未登记的专名。")
    else:
        lines.append("结论：%d 个专名在正文里出现过，但设定集/素材卡/口径表里都没有条目。"
                     % d.get("found_total", 0))
        lines.append("")
        for it in (d.get("found") or [])[:40]:
            f = it["first"]
            lines.append("· %s（出现 %d 次，首见 第 %d 章 第 %d 行）"
                         % (it["name"], it["count"], f["chapter"], f["line"]))
            lines.append("  原句：%s" % f["quote"])
        if d.get("found_total", 0) > 40:
            lines.append("  …还有 %d 个" % (d["found_total"] - 40))
        lines.append("")
        lines.append("怎么处置：要么把这几个名字补进设定集（它是正典的一部分），"
                     "要么把正文里的名字改回已有条目 —— 只留正文不登记，下一章就会和它打架。")
    for n in (d.get("notes") or []):
        lines.append("注：%s" % n)
    lines.append("口径：%s" % d.get("rule", ""))
    return "\n".join(lines)


def render(result):
    """人读版：每问一句，先给结论，再给原句，最后提醒别编。"""
    r = result or {}
    lines = ["[canon-qa] 问：%s" % r.get("question", "")]
    lines.append("结论：%s —— %s" % (VERDICT_LABEL.get(r.get("verdict"), r.get("verdict")),
                                  r.get("headline", "")))
    if r.get("subject"):
        lines.append("对象：%s（扫了 %d 章正文）" % (r["subject"], r.get("chapters_scanned", 0)))

    entries = r.get("setting_entries") or []
    if entries:
        lines.append("")
        lines.append("设定集里的条目：")
        for e in entries[:4]:
            lines.append("  · [%s] %s —— %s" % (e.get("kind"), e.get("where"), e.get("quote")))

    for i, f in enumerate(r.get("findings") or [], 1):
        lines.append("")
        tag = "有" if f.get("status") == GROUNDED else "没写"
        lines.append("%d) %s  → %s" % (i, f.get("clause"), tag))
        lines.append("   %s" % f.get("answer"))
        for ev in (f.get("evidence") or [])[:3]:
            if ev.get("chapter"):
                lines.append("   出处：第 %d 章 第 %d 行（%s）"
                             % (ev.get("chapter"), ev.get("line"), ev.get("file")))
            else:
                lines.append("   出处：%s“%s”第 %d 行（%s）"
                             % (ev.get("kind") or "素材", ev.get("label") or "",
                                ev.get("line"), ev.get("file")))
            lines.append("   原句：%s" % ev.get("quote"))
        if f.get("note"):
            lines.append("   提醒：%s" % f["note"])

    if r.get("suggestions"):
        lines.append("")
        lines.append("相近名字（只是线索，不要拿它代替答案）：")
        for s in r["suggestions"]:
            lines.append("  · %s（%s，%s）" % (s.get("name"), s.get("kind"), s.get("why")))

    for n in (r.get("notes") or []):
        lines.append("")
        lines.append("注：%s" % n)

    lines.append("")
    lines.append("口径：%s" % r.get("rule"))
    return "\n".join(lines)
