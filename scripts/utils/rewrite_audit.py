# -*- coding: utf-8 -*-
"""改稿前后对比：从**作者自己删/改/加了什么**，反推“哪里要重写、为什么、怎么写”。

## 要治的病

作者 2026-12-06 原话：

> “我正在手工改稿 OB35，改完进行前后对比，马上有‘哪里要重写’‘为什么要重写’‘怎么重写’
>  ‘绒花墨坊怎么把文写好’的真实判据。”

在此之前，墨坊的写作判据全是**别人定的**（结构指标、病灶词表、字数区间）：它们能说
“这章对白太多”，说不出“这一句该删”。**作者自己的改稿动作才是最硬的那条判据** ——
他删掉的东西，就是模型下次不该写的东西。

## 判据（确定性，全部可复算）

两稿按段落对齐（`difflib.SequenceMatcher`），逐段归因：

| 归因 | 什么时候成立 |
|---|---|
| 总结句 | 改前有“就这样 / 他终于明白 / 也就是说 / 总之”，改后没有 |
| 解释腔 | 改前有“因为 / 所以 / 于是 / 其实 / 为的是”，改后没有 |
| 模糊词 | 改前有“似乎 / 仿佛 / 大概 / 莫名”，改后没有 |
| 感受直说 | 改前有“他感到 / 她觉得自己 / 心里一阵”，改后没有 |
| 程度副词 | 改前有“非常 / 极其 / 格外 / 有些”，改后没有 |
| 压缩 | 改后汉字数 ≤ 改前 85% |
| 扩写 | 改后汉字数 ≥ 改前 115% |
| 拆句 | 改后平均句长 ≤ 改前 80% 且句数变多 |
| 改成对白 | 改后整段是引号对白、改前不是 |
| 整段删除 | 对齐结果是 delete |
| 重述 | 字面改了但以上都不成立（同义改写，归因不明，不猜） |

## 边界（如实说）

- 只比**字面**：同义改写会被记成“重述”，不硬猜作者意图；
- 标点是中文标点；只吃 `.md` / `.txt`（`.docx` 请先用导入功能转成 md）；
- 只读：不写任何文件、不调模型。判据草案是**给你粘**的，不自动写进 `writing_rules.md`。
"""

from __future__ import annotations

import difflib
import re
from pathlib import Path

from utils.prose_metrics import analyze, paragraphs
from utils.word_count import count_cn_words

#: 归因分组：(名字, 触发词, 改法)
MARKER_GROUPS = (
    ("总结句",
     ("就这样", "从此", "这意味着", "这说明", "也就是说", "换句话说", "总之",
      "总而言之", "他终于明白", "她终于明白", "他明白了", "她明白了"),
     "删掉段末的总结/点题句，让动作、对白或一个物件收尾"),
    ("解释腔",
     ("因为", "所以", "于是", "其实", "原因", "为的是", "目的是", "打算去", "准备去"),
     "把因果与动机说明换成可看见的动作：他做了什么，读者自己会推"),
    ("模糊词",
     ("似乎", "仿佛", "好像", "不知为何", "莫名", "隐隐", "大概", "或许", "也许"),
     "删掉不确定修饰，直接写发生了什么（“似乎有人” → “门动了一下”）"),
    ("感受直说",
     ("他感到", "她感到", "他觉得自己", "她觉得自己", "心里一阵", "心中一紧", "心头一暖"),
     "别写“他感到X”，写让读者看见X的那个动作或生理反应"),
    ("程度副词",
     ("非常", "十分", "极其", "格外", "异常", "特别", "有些", "略微"),
     "删掉程度副词：形容词自己要有力，靠副词撑起来的力度是假的"),
)

#: 归因 → 改法（结构性归因也给一句）
STRUCT_FIX = {
    "压缩": "整段压掉冗余：先删解释与铺垫，再删重复的形容词，最后才动事件",
    "扩写": "这一段值得写细：把动作拆成可看见的步骤，别用形容词代替动作",
    "拆句": "长句拆短；一句只做一件事，读者不用回头数主语",
    "改成对白": "能让人物自己说的，就别由叙述者转述",
    "整段删除": "整段删掉的东西，下次别写：它不承担情节，也不承担人物",
    "重述": "只是换了个说法 —— 这类改动不构成写作判据（不猜你的意图）",
    "新增段": "新加的段落看它承担什么：承担信息或人物就给足，只承担气氛就并进相邻段",
}

NEW_PARA = "新增段"

SUFFIXES = (".md", ".txt", ".markdown")


def _split_blocks(text):
    """切段：先按空行，再把“一行一段”的稿子按行切开。

    为什么不能只用 `prose_metrics.paragraphs`：它按空行切，而作者手上的稿子常常
    **一行一段、行间没有空行** —— 整篇会被当成一个巨段，对比结果就全成了“新增 4 段”。
    判据：一个块里有多行、且平均行长 < 80 字（不是软换行）→ 一行一段。
    """
    blocks = paragraphs(text)
    out = []
    for b in blocks:
        lines = [ln.strip() for ln in str(b).split("\n") if ln.strip()]
        if len(lines) > 1 and sum(len(ln) for ln in lines) / float(len(lines)) < 80:
            out.extend(lines)
        else:
            out.append(b.strip())
    return [p for p in out if p]


def read_source(path):
    """读一个文件或一个目录（目录里按文件名排序拼接）。返回 (text, files)。"""
    p = Path(path)
    if p.is_file():
        if p.suffix.lower() not in SUFFIXES:
            raise ValueError("只吃 %s，读到的是 %s" % (" / ".join(SUFFIXES), p.suffix))
        return p.read_text(encoding="utf-8", errors="replace"), [str(p)]
    if not p.is_dir():
        raise ValueError("路径不存在：%s" % p)
    files, chunks = [], []
    for f in sorted(p.rglob("*")):
        if f.is_file() and f.suffix.lower() in SUFFIXES:
            files.append(str(f))
            chunks.append(f.read_text(encoding="utf-8", errors="replace"))
    if not files:
        raise ValueError("目录里没有 %s：%s" % (" / ".join(SUFFIXES), p))
    return "\n\n".join(chunks), files


def _hits(text, words):
    return sum(str(text).count(w) for w in words)


def _norm(p):
    """对齐用的规范化：去掉全部空白与标点差异（只看字面是否同一段）。"""
    return re.sub(r"\s+", "", str(p or ""))


def _pair_tags(before, after):
    """一段改动 → 归因列表（可多条）。"""
    tags = []
    for name, words, _fix in MARKER_GROUPS:
        if _hits(before, words) > _hits(after, words):
            tags.append(name)

    mb, ma = analyze(before), analyze(after)
    if mb["hanzi"] and ma["hanzi"]:
        ratio = ma["hanzi"] / float(mb["hanzi"])
        if ratio <= 0.85:
            tags.append("压缩")
        elif ratio >= 1.15:
            tags.append("扩写")
        if (mb["avg_sentence"] and mb["sentences"] and
                ma["avg_sentence"] <= mb["avg_sentence"] * 0.8 and
                ma["sentences"] > mb["sentences"]):
            tags.append("拆句")
    if str(after).lstrip().startswith("“") and not str(before).lstrip().startswith("“"):
        tags.append("改成对白")
    if not tags:
        tags.append("重述")
    # 去重保序
    seen, out = set(), []
    for t in tags:
        if t not in seen:
            seen.add(t)
            out.append(t)
    return out


def _snippet(text, n=70):
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    return s if len(s) <= n else s[:n] + "…"


def audit(before_text, after_text, name=""):
    """对比两稿，返回结构化结果（见模块顶部判据）。"""
    pb = _split_blocks(before_text)
    pa = _split_blocks(after_text)
    sm = difflib.SequenceMatcher(a=[_norm(p) for p in pb], b=[_norm(p) for p in pa],
                                 autojunk=False)

    changes = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        if tag == "replace":
            # 块内**按相似度配对**，不按位置硬配。
            # 为什么：一处 replace 可能是 3 段变 5 段（删了 1 段、插了 2 段对白），
            # 按位置配对会把“新插的对白”配到一段不相干的旧叙述上，归因就假了。
            pairs, rest_b, rest_a = [], [], []
            scored = []
            for i in range(i1, i2):
                for j in range(j1, j2):
                    r = difflib.SequenceMatcher(a=_norm(pb[i]), b=_norm(pa[j]),
                                                autojunk=False).ratio()
                    scored.append((r, i, j))
            scored.sort(reverse=True)
            used_i, used_j = set(), set()
            for r, i, j in scored:
                if i in used_i or j in used_j or r < 0.3:
                    continue
                used_i.add(i)
                used_j.add(j)
                pairs.append((i, j))
            pairs.sort()
            for i in range(i1, i2):
                if i not in used_i:
                    rest_b.append(i)
            for j in range(j1, j2):
                if j not in used_j:
                    rest_a.append(j)
            for i, j in pairs:
                b, a = pb[i], pa[j]
                changes.append({"kind": "改写", "before_idx": i, "after_idx": j,
                                "before": b, "after": a, "tags": _pair_tags(b, a)})
            for i in rest_b:
                changes.append({"kind": "删除", "before_idx": i, "after_idx": None,
                                "before": pb[i], "after": "", "tags": ["整段删除"]})
            for j in rest_a:
                changes.append({"kind": "新增", "before_idx": None, "after_idx": j,
                                "before": "", "after": pa[j], "tags": [NEW_PARA]})
        elif tag == "delete":
            for k in range(i1, i2):
                changes.append({"kind": "删除", "before_idx": k, "after_idx": None,
                                "before": pb[k], "after": "", "tags": ["整段删除"]})
        elif tag == "insert":
            for k in range(j1, j2):
                changes.append({"kind": "新增", "before_idx": None, "after_idx": k,
                                "before": "", "after": pa[k], "tags": [NEW_PARA]})

    # 归因统计（新增段不进“为什么删”的统计，单列）
    counts = {}
    for c in changes:
        for t in c["tags"]:
            counts[t] = counts.get(t, 0) + 1

    attributions = []
    for tag, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])):
        fix = STRUCT_FIX.get(tag)
        if not fix:
            fix = next((f for name_, _w, f in MARKER_GROUPS if name_ == tag), "")
        ex = [c for c in changes if tag in c["tags"]][:2]
        attributions.append({
            "tag": tag, "count": n, "fix": fix,
            "examples": [{"before_idx": c["before_idx"], "after_idx": c["after_idx"],
                          "before": _snippet(c["before"]), "after": _snippet(c["after"])}
                         for c in ex],
        })

    m_before, m_after = analyze(before_text), analyze(after_text)
    criteria = _criteria(m_before, m_after, attributions)

    notes = []
    if not pb or not pa:
        notes.append("有一侧是空的：没有改动可判。")
    if m_after["hanzi"] and m_before["hanzi"]:
        pct = (m_after["hanzi"] - m_before["hanzi"]) / float(m_before["hanzi"]) * 100
        if abs(pct) < 1:
            notes.append("两稿字数几乎一样：这次改动是**换写法**，不是增删。")
    notes.append("只比字面：同义改写记成“重述”，不猜意图；.docx 请先转 md。")

    return {
        "ok": True,
        "name": str(name or ""),
        "metrics": {"before": m_before, "after": m_after},
        "paragraphs": {"before": len(pb), "after": len(pa)},
        "changes": changes,
        "change_count": len(changes),
        "changed_paragraphs": len({c["before_idx"] for c in changes if c["before_idx"] is not None}),
        "attributions": attributions,
        "criteria": criteria,
        "notes": notes,
        "rule": "判据来自你自己的改动；草案不自动写进 writing_rules.md。",
    }


def _pct(before, after):
    try:
        return round((after - before) / float(before) * 100, 1)
    except (TypeError, ZeroDivisionError):
        return None


def _criteria(m_before, m_after, attributions):
    """把统计变成“怎么写”的判据草案。

    只给**出现 ≥2 次**的归因出条目 —— 一次改动是偶然，两次以上才是习惯。
    """
    out = []
    for item in attributions:
        if item["tag"] == NEW_PARA or item["tag"] == "重述":
            continue
        if item["count"] < 2:
            continue
        ex = item["examples"][0] if item["examples"] else {}
        out.append({
            "id": "R-%s" % item["tag"],
            "rule": "少写“%s”：本次改稿删掉/改掉了 %d 处。%s"
                    % (item["tag"], item["count"], item["fix"]),
            "basis": "%s × %d" % (item["tag"], item["count"]),
            "example": "改前：%s\n改后：%s" % (ex.get("before", ""), ex.get("after", "")),
        })

    han_pct = _pct(m_before["hanzi"], m_after["hanzi"])
    sent_pct = _pct(m_before["avg_sentence"], m_after["avg_sentence"])
    if han_pct is not None and abs(han_pct) >= 5:
        direction = "偏长（改稿以删为主）" if han_pct < 0 else "偏短（改稿以补为主）"
        out.append({
            "id": "R-篇幅",
            "rule": "初稿%s：汉字 %d → %d（%+.1f%%）。按这个比例设字数余量，别等写完再砍。"
                    % (direction, m_before["hanzi"], m_after["hanzi"], han_pct),
            "basis": "汉字 %d → %d" % (m_before["hanzi"], m_after["hanzi"]),
            "example": "段数 %d → %d" % (m_before["paragraphs"], m_after["paragraphs"]),
        })
    if sent_pct is not None and abs(sent_pct) >= 10:
        out.append({
            "id": "R-句长",
            "rule": "句长要%s：平均句长 %.1f → %.1f 字（%+.1f%%）。"
                    % ("短" if sent_pct < 0 else "长", m_before["avg_sentence"],
                       m_after["avg_sentence"], sent_pct),
            "basis": "平均句长 %.1f → %.1f" % (m_before["avg_sentence"], m_after["avg_sentence"]),
            "example": "短句占比 %.0f%% → %.0f%%"
                       % (m_before["short_sentence_ratio"] * 100,
                          m_after["short_sentence_ratio"] * 100),
        })
    dlg_before, dlg_after = m_before["dialogue_paragraphs"], m_after["dialogue_paragraphs"]
    if dlg_before or dlg_after:
        out.append({
            "id": "R-对白",
            "rule": "对白段 %d → %d（%+.1f%%）：能让人物说的，别由叙述者转述。"
                    % (dlg_before, dlg_after, (_pct(dlg_before, dlg_after) or 0)),
            "basis": "对白段 %d → %d" % (dlg_before, dlg_after),
            "example": "段末短句占比 %.0f%% → %.0f%%"
                       % (m_before["end_short_ratio"] * 100,
                          m_after["end_short_ratio"] * 100),
        })
    return out


def render(d):
    """人读版：按作者给的四句话分节。"""
    d = d or {}
    mb, ma = (d.get("metrics") or {}).get("before") or {}, (d.get("metrics") or {}).get("after") or {}
    lines = ["[rewrite-audit] 改稿前后对比%s" % (("：" + d["name"]) if d.get("name") else "")]
    lines.append("")
    lines.append("一、总量")
    lines.append("  汉字 %d → %d（%s）· 段 %d → %d · 句均长 %.1f → %.1f 字 · 对白段 %d → %d"
                 % (mb.get("hanzi", 0), ma.get("hanzi", 0),
                    ("%+.1f%%" % _pct(mb.get("hanzi", 0), ma.get("hanzi", 0)))
                    if _pct(mb.get("hanzi", 0), ma.get("hanzi", 0)) is not None else "—",
                    mb.get("paragraphs", 0), ma.get("paragraphs", 0),
                    mb.get("avg_sentence", 0), ma.get("avg_sentence", 0),
                    mb.get("dialogue_paragraphs", 0), ma.get("dialogue_paragraphs", 0)))

    lines.append("")
    lines.append("二、哪里要重写（%d 处）" % d.get("change_count", 0))
    if not d.get("changes"):
        lines.append("  两稿没有段落级差异。")
    for c in (d.get("changes") or [])[:30]:
        where = ("第 %d 段" % (c["before_idx"] + 1)) if c.get("before_idx") is not None \
            else ("新增于第 %d 段后" % ((c.get("after_idx") or 0)))
        lines.append("  · %s [%s] %s" % (where, " / ".join(c.get("tags") or []), c["kind"]))
        if c.get("before"):
            lines.append("      改前：%s" % _snippet(c["before"], 60))
        if c.get("after"):
            lines.append("      改后：%s" % _snippet(c["after"], 60))
    if len(d.get("changes") or []) > 30:
        lines.append("  …还有 %d 处" % (len(d["changes"]) - 30))

    lines.append("")
    lines.append("三、为什么要重写（按归因计数）")
    if not d.get("attributions"):
        lines.append("  没有可归因的改动。")
    for a in d.get("attributions") or []:
        lines.append("  · %s × %d —— %s" % (a["tag"], a["count"], a["fix"]))

    lines.append("")
    lines.append("四、怎么重写（每条给样板）")
    shown = 0
    for a in d.get("attributions") or []:
        for ex in (a.get("examples") or [])[:1]:
            lines.append("  [%s] 改前：%s" % (a["tag"], ex.get("before", "")))
            lines.append("           改后：%s" % ex.get("after", ""))
            shown += 1
    if not shown:
        lines.append("  （没有可对照的样板）")

    lines.append("")
    lines.append("五、绒花墨坊怎么把文写好（判据草案，待你确认）")
    if not d.get("criteria"):
        lines.append("  这次改动还不足以形成判据（每条判据至少要 2 次同类改动）。")
    for c in d.get("criteria") or []:
        lines.append("  · [%s] %s" % (c["id"], c["rule"]))
        lines.append("      依据：%s" % c["basis"])
        if c.get("example"):
            lines.append("      " + c["example"].replace("\n", " / "))

    for n in d.get("notes") or []:
        lines.append("")
        lines.append("注：%s" % n)
    lines.append("")
    lines.append("口径：%s" % d.get("rule", ""))
    return "\n".join(lines)
