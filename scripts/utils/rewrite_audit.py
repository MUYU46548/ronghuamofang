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
import hashlib
import json
import math
import re
import time
from collections import Counter
from pathlib import Path

from utils.prose_metrics import analyze, paragraphs, strip_body
from utils.file_io import read_text, write_text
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

SUFFIXES = (".md", ".txt", ".markdown", ".docx")

RECEIPTS_REL = Path("data") / "review" / "rewrite_receipts"
LATEST_REL = Path("data") / "review" / "rewrite_latest.json"

_SENT_RE = re.compile(
    r"[^。！？!?…\n]+[。！？!?…]+[\u201d\u2019\u300d\u300f\"']?"
    r"|[^。！？!?…\n]+$")
_CHAPTER_RE = re.compile(
    r"^[#\s]*第\s*([0-9一二三四五六七八九十百千零两]+)\s*章(?:\s+.*)?$")
_TIME_RE = re.compile(
    r"(?:[0-9]{4}|[二〇零一二三四五六七八九]{4})\s*年\s*"
    r"(?:[0-9]{1,2}|[一二三四五六七八九十]{1,3})?\s*月?")
_QUOTE_RE = re.compile(r"[\u201c\u300c\u300e《\"]([^\u201d\u300d\u300f》\"\n]*)[\u201d\u300d\u300f》\"]")
_CN_DIG = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
           "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}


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
        suf = p.suffix.lower()
        if suf not in SUFFIXES:
            raise ValueError("只吃 %s，读到的是 %s" % (" / ".join(SUFFIXES), p.suffix))
        if suf == ".docx":
            from import_docx import extract_text
            return extract_text(p), [str(p)]
        return p.read_text(encoding="utf-8", errors="replace"), [str(p)]
    if not p.is_dir():
        raise ValueError("路径不存在：%s" % p)
    files, chunks = [], []
    for f in sorted(p.rglob("*")):
        if f.is_file() and f.suffix.lower() in SUFFIXES:
            files.append(str(f))
            if f.suffix.lower() == ".docx":
                from import_docx import extract_text
                chunks.append(extract_text(f))
            else:
                chunks.append(f.read_text(encoding="utf-8", errors="replace"))
    if not files:
        raise ValueError("目录里没有 %s：%s" % (" / ".join(SUFFIXES), p))
    return "\n\n".join(chunks), files


def _cn_or_int(s):
    s = str(s or "").strip()
    if s.isdigit():
        return int(s)
    if "十" in s:
        left, right = s.split("十", 1)
        return (_CN_DIG.get(left, 1) if left else 1) * 10 + (
            _CN_DIG.get(right, 0) if right else 0)
    return _CN_DIG.get(s)


def _sentences(text):
    """按句末标点切句；跳过 Markdown 标题、章标题行与空行（与 provenance 同口径）。"""
    out = []
    for line in str(text or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or _CHAPTER_RE.match(line):
            continue
        for s in _SENT_RE.findall(line):
            s = s.strip()
            if s:
                out.append(s)
    return out


def _snorm(s):
    """句级对齐的归一：去空白与常见标点，只看字面。"""
    return re.sub(
        r"[\s，。！？!?…；;：:、\u201c\u201d\"'\u2018\u2019（）()《》〈〉【】\[\]\-—]",
        "", str(s or ""))


def _wsnorm(text):
    return re.sub(r"\s+", "", str(text or ""))


def _ngrams_cjk(s, n):
    cjk = re.sub(r"[^\u4e00-\u9fff]", "", str(s or ""))
    return [cjk[i:i + n] for i in range(max(0, len(cjk) - n + 1))]


def _sim(a, b):
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()


def _p90(values):
    vals = sorted(values)
    if not vals:
        return 0
    return vals[min(len(vals) - 1, int(math.ceil(len(vals) * 0.9)) - 1)]


def _metrics_full(text):
    """§2 口径：在 prose_metrics.analyze 上补句/段/对白/复读/标点。"""
    m = analyze(text)
    body = strip_body(text)
    paras = paragraphs(text)
    sents = _sentences(text)
    slen = [count_cn_words(s) for s in sents]
    plen = [len(p) for p in paras]
    quoted_chars = sum(len(x) for x in _QUOTE_RE.findall(body))
    non_ws = len(_wsnorm(body))
    dlg_paras = sum(1 for p in paras if re.search(r"[\u201c\u300c\u300e《\"]", p))
    m.update({
        "non_ws_chars": non_ws,
        "sentence_count": len(sents),
        "sentence_len_median": (sorted(slen)[len(slen) // 2] if slen else 0),
        "para_len_median": (sorted(plen)[len(plen) // 2] if plen else 0),
        "para_len_p90": _p90(plen),
        "single_sentence_para_ratio": (
            round(sum(1 for p in paras if len(_sentences(p)) == 1) / len(paras), 3)
            if paras else 0.0),
        "dialogue_char_ratio": round(quoted_chars / non_ws, 3) if non_ws else 0.0,
        "dialogue_para_ratio": round(dlg_paras / len(paras), 3) if paras else 0.0,
        "time_anchors": len(_TIME_RE.findall(body)),
        "ascii_double_quote": body.count('"'),
        "corner_quote": body.count("\u300c") + body.count("\u300d"),
        "markdown_star": body.count("*"),
        "soft_linebreaks": len(re.findall(r"(?<!\n)\n(?!\n)", body)),
        "top_3grams": [{"gram": g, "count": c}
                       for g, c in Counter(_ngrams_cjk(body, 3)).most_common(20)
                       if c >= 2],
        "top_6grams": [{"gram": g, "count": c}
                       for g, c in Counter(_ngrams_cjk(body, 6)).most_common(20)
                       if c >= 2],
    })
    # 重复整句（≥8 汉字）
    sc = Counter(_snorm(s) for s in sents if count_cn_words(s) >= 8)
    m["repeat_sentences"] = [{"text": t[:80], "count": c}
                             for t, c in sc.most_common(10) if c >= 2]
    return m


def _hits(text, words):
    return sum(str(text).count(w) for w in words)


def text_metrics(text):
    """公开的文本口径（§2：句/段/对白/单句成段/重复句/模板 3-gram）。

    2026-12-31：验收参照线（utils/acceptance_line.py）要读终稿的对白占比与
    单句成段比例，不能另写一套切段/切句口径 —— 这里把已有的 `_metrics_full`
    公开出来，仍是同一份实现。
    """
    return _metrics_full(text)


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


def _candidate_sims(nb, na):
    """句级候选：4-gram 倒排（不够再退 3-gram），每句最多评 80 个候选。"""
    idx4, idx3 = {}, {}
    for j, s in enumerate(na):
        for g in set(_ngrams_cjk(s, 4)):
            lst = idx4.setdefault(g, [])
            if len(lst) < 120:
                lst.append(j)
        for g in set(_ngrams_cjk(s, 3)):
            lst = idx3.setdefault(g, [])
            if len(lst) < 120:
                lst.append(j)
    out = []
    for s in nb:
        g4 = set(_ngrams_cjk(s, 4))
        cand = Counter()
        for g in g4:
            for j in idx4.get(g, []):
                cand[j] += 1
        if not cand:
            g3 = set(_ngrams_cjk(s, 3))
            for g in g3:
                for j in idx3.get(g, []):
                    cand[j] += 1
        if not cand and len(na) <= 400:
            cand = Counter(range(len(na)))
        sims = {}
        for j, _c in cand.most_common(80):
            r = _sim(s, na[j])
            if r >= 0.70:
                sims[j] = r
        out.append(sims)
    return out


def _unused_runs(used, total):
    runs, i = [], 0
    used = set(used)
    while i < total:
        if i in used:
            i += 1
            continue
        j = i
        while j < total and j not in used:
            j += 1
        runs.append(list(range(i, j)))
        i = j
    return runs


def _align_sentences(before_text, after_text):
    """句子级对齐：支持改写、合并、拆分、移动、删除、新增。"""
    bs = _sentences(before_text)
    as_ = _sentences(after_text)
    nb = [_snorm(s) for s in bs]
    na = [_snorm(s) for s in as_]
    if not bs or not as_:
        return {
            "before_count": len(bs), "after_count": len(as_),
            "exact_before": 0, "exact_after": 0,
            "exact_ratio_before": 0.0, "exact_ratio_after": 0.0,
            "rewrite_before": 0, "rewrite_after": 0,
            "new_after": len(as_), "removed_before": len(bs),
            "new_ratio_after": (1.0 if as_ else 0.0),
            "removed_ratio_before": (1.0 if bs else 0.0),
            "matched_08_after": 0, "matched_08_ratio_after": 0.0,
            "moved_count": 0, "merged_count": 0, "split_count": 0,
            "changes": [],
        }
    sims = _candidate_sims(nb, na)
    scored = []
    for i, jr in enumerate(sims):
        for j, r in jr.items():
            scored.append((r, i, j))
    scored.sort(key=lambda x: (-x[0], x[1], x[2]))
    used_b, used_a = set(), set()
    pairs = []
    for r, i, j in scored:
        if i in used_b or j in used_a:
            continue
        rb = _sim(_wsnorm(bs[i]), _wsnorm(as_[j]))
        if max(r, rb) < 0.75:
            continue
        used_b.add(i)
        used_a.add(j)
        pairs.append([i, j, rb, r])

    # ---- 合并：2–4 个连续旧句 → 1 个新句 ----
    merged = []
    for j in [j for j in range(len(as_)) if j not in used_a]:
        if j in used_a:
            continue
        cands = []
        for run in _unused_runs(used_b, len(bs)):
            for k in range(2, min(4, len(run)) + 1):
                for st in range(0, len(run) - k + 1):
                    grp = tuple(run[st:st + k])
                    if any(x in used_b for x in grp):
                        continue
                    joined = "".join(nb[x] for x in grp)
                    if not joined:
                        continue
                    lj = len(na[j])
                    if not (0.45 * lj <= len(joined) <= 1.7 * lj):
                        continue
                    cands.append((abs(len(joined) - lj), grp, joined))
        cands.sort(key=lambda x: x[0])
        best = None
        for _d, grp, joined in cands[:80]:
            r = _sim(joined, na[j])
            if r >= 0.75 and (best is None or r > best[0]):
                raw_join = "".join(_wsnorm(bs[x]) for x in grp)
                best = (r, grp, _sim(raw_join, _wsnorm(as_[j])))
        if best:
            r, grp, rr = best
            if any(x in used_b for x in grp):
                continue
            used_b.update(grp)
            used_a.add(j)
            merged.append((grp, j, rr, r))

    # ---- 拆分：1 个旧句 → 2–4 个连续新句 ----
    splits = []
    for i in [i for i in range(len(bs)) if i not in used_b]:
        if i in used_b:
            continue
        cands = []
        for run in _unused_runs(used_a, len(as_)):
            for k in range(2, min(4, len(run)) + 1):
                for st in range(0, len(run) - k + 1):
                    grp = tuple(run[st:st + k])
                    joined = "".join(na[x] for x in grp)
                    if not joined:
                        continue
                    li = len(nb[i])
                    if not (0.45 * li <= len(joined) <= 1.7 * li):
                        continue
                    cands.append((abs(len(joined) - li), grp, joined))
        cands.sort(key=lambda x: x[0])
        best = None
        for _d, grp, joined in cands[:80]:
            r = _sim(nb[i], joined)
            if r >= 0.75 and (best is None or r > best[0]):
                raw_join = "".join(_wsnorm(as_[x]) for x in grp)
                best = (r, grp, _sim(_wsnorm(bs[i]), raw_join))
        if best:
            r, grp, rr = best
            if any(x in used_a for x in grp):
                continue
            used_a.update(grp)
            used_b.add(i)
            splits.append((i, grp, rr, r))

    # 与已配对句相邻的未配对句：一句被拆成“已配对 + 邻句”/两旧句合并对到一已配对句
    # （只识别“合并/拆分”，不把它们误算成删除 + 改写）
    if pairs:
        remain_pairs = []
        for i, j, rb, rsn in pairs:
            used_b.discard(i)
            best = None
            for k in (2, 3):
                for st in range(0, k):
                    grp = tuple(range(i - st, i - st + k))
                    if not grp or grp[0] < 0 or grp[-1] >= len(bs):
                        continue
                    if i not in grp:
                        continue
                    if any(x != i and x in used_b for x in grp):
                        continue
                    joined = "".join(nb[x] for x in grp)
                    lj = max(len(na[j]), 1)
                    if not (0.45 * lj <= len(joined) <= 1.7 * lj):
                        continue
                    r = _sim(joined, na[j])
                    if r >= 0.75 and (best is None or r > best[0]):
                        best = (r, grp, _sim("".join(_wsnorm(bs[x]) for x in grp),
                                             _wsnorm(as_[j])))
            if best and len(best[1]) > 1:
                r, grp, rr = best
                used_b.update(grp)
                merged.append((grp, j, rr, r))
            else:
                used_b.add(i)
                remain_pairs.append((i, j, rb, rsn))
        pairs = remain_pairs

    if pairs:
        remain_pairs = []
        for i, j, rb, rsn in pairs:
            used_a.discard(j)
            best = None
            for k in (2, 3):
                for st in range(0, k):
                    grp = tuple(range(j - st, j - st + k))
                    if not grp or grp[0] < 0 or grp[-1] >= len(as_):
                        continue
                    if j not in grp:
                        continue
                    if any(x != j and x in used_a for x in grp):
                        continue
                    joined = "".join(na[x] for x in grp)
                    li = max(len(nb[i]), 1)
                    if not (0.45 * li <= len(joined) <= 1.7 * li):
                        continue
                    r = _sim(nb[i], joined)
                    if r >= 0.75 and (best is None or r > best[0]):
                        best = (r, grp, _sim(_wsnorm(bs[i]),
                                             "".join(_wsnorm(as_[x]) for x in grp)))
            if best and len(best[1]) > 1:
                r, grp, rr = best
                used_a.update(grp)
                splits.append((i, grp, rr, r))
            else:
                used_a.add(j)
                remain_pairs.append((i, j, rb, rsn))
        pairs = remain_pairs

    # ---- 移动：1:1 配对里离开最长递增子序列的句子 ----
    pairs.sort(key=lambda x: x[0])
    moved_i = set()
    if pairs:
        import bisect
        tails, tails_k, prev = [], [], [-1] * len(pairs)
        for k, (_i, j, _rb, _r) in enumerate(pairs):
            pos = bisect.bisect_left(tails, j)
            if pos == len(tails):
                tails.append(j)
                tails_k.append(k)
            else:
                tails[pos] = j
                tails_k[pos] = k
            prev[k] = tails_k[pos - 1] if pos > 0 else -1
        keep = set()
        k = tails_k[-1] if tails_k else -1
        while k >= 0:
            keep.add(k)
            k = prev[k]
        for k in range(len(pairs)):
            if k not in keep:
                moved_i.add(pairs[k][0])

    changes = []
    for i, j, rb, rsn in pairs:
        b, a = bs[i], as_[j]
        exact = _wsnorm(b) == _wsnorm(a)
        moved = i in moved_i
        kind = ("移动" if exact else "移动改写") if moved else (
            "逐字保留" if exact else "改写")
        tags = ["移动"] if moved else []
        if not exact and not moved:
            tags = _pair_tags(b, a)
        changes.append({
            "kind": kind, "before_indices": [i], "after_indices": [j],
            "before": b, "after": a, "ratio": round(max(rb, rsn), 3),
            "moved": bool(moved), "exact": bool(exact), "tags": tags,
        })
    for grp, j, rr, rsn in merged:
        changes.append({
            "kind": "合并", "before_indices": list(grp), "after_indices": [j],
            "before": "".join(bs[x] for x in grp), "after": as_[j],
            "ratio": round(max(rr, rsn), 3), "moved": False,
            "exact": False, "tags": ["合并"],
        })
    for i, grp, rr, rsn in splits:
        changes.append({
            "kind": "拆分", "before_indices": [i], "after_indices": list(grp),
            "before": bs[i], "after": "".join(as_[x] for x in grp),
            "ratio": round(max(rr, rsn), 3), "moved": False,
            "exact": False, "tags": ["拆分"],
        })
    for i in range(len(bs)):
        if i in used_b:
            continue
        changes.append({
            "kind": "删除句", "before_indices": [i], "after_indices": [],
            "before": bs[i], "after": "", "ratio": 0.0, "moved": False,
            "exact": False, "tags": ["整句删除"],
        })
    for j in range(len(as_)):
        if j in used_a:
            continue
        changes.append({
            "kind": "新增句", "before_indices": [], "after_indices": [j],
            "before": "", "after": as_[j], "ratio": 0.0, "moved": False,
            "exact": False, "tags": ["新增句"],
        })
    changes.sort(key=lambda c: ((c["before_indices"][0]
                                 if c["before_indices"] else 10 ** 9),
                                (c["after_indices"][0]
                                 if c["after_indices"] else 10 ** 9)))

    # 计数：逐字按原文完全相等；改写按相似度 ≥0.75（合并/拆分计入改写）
    ex_b = ex_a = rw_b = rw_a = m08 = 0
    for i, j, rb, rsn in pairs:
        if _wsnorm(bs[i]) == _wsnorm(as_[j]):
            ex_b += 1
            ex_a += 1
        else:
            rw_b += 1
            rw_a += 1
        if max(rb, rsn) >= 0.8:
            m08 += 1
    for grp, j, rr, rsn in merged:
        rw_b += len(grp)
        rw_a += 1
        if max(rr, rsn) >= 0.8:
            m08 += 1
    for i, grp, rr, rsn in splits:
        rw_b += 1
        rw_a += len(grp)
        if max(rr, rsn) >= 0.8:
            m08 += 1
    n_b, n_a = len(bs), len(as_)
    new_a = n_a - len(used_a)
    del_b = n_b - len(used_b)
    moved_count = sum(1 for c in changes if c.get("moved"))
    return {
        "before_count": n_b, "after_count": n_a,
        "exact_before": ex_b, "exact_after": ex_a,
        "exact_ratio_before": round(ex_b / n_b, 3) if n_b else 0.0,
        "exact_ratio_after": round(ex_a / n_a, 3) if n_a else 0.0,
        "rewrite_before": rw_b, "rewrite_after": rw_a,
        "new_after": new_a, "removed_before": del_b,
        "new_ratio_after": round(new_a / n_a, 3) if n_a else 0.0,
        "removed_ratio_before": round(del_b / n_b, 3) if n_b else 0.0,
        "matched_08_after": m08,
        "matched_08_ratio_after": round(m08 / n_a, 3) if n_a else 0.0,
        "moved_count": moved_count,
        "merged_count": len(merged), "split_count": len(splits),
        "changes": changes,
    }


def _chapter_names(text):
    """按章标题切块，返回 [(章号或序号, 标题, 正文)]。"""
    lines = str(text or "").splitlines()
    marks = []
    for k, line in enumerate(lines):
        m = _CHAPTER_RE.match(line.strip())
        if m:
            marks.append((k, _cn_or_int(m.group(1)), line.strip()))
    if not marks:
        return [(1, "全书", text)]
    out = []
    for n, (k, num, title) in enumerate(marks):
        end = marks[n + 1][0] if n + 1 < len(marks) else len(lines)
        out.append((num or (n + 1), title, "\n".join(lines[k:end])))
    return out


def _chapter_stats(before_text, after_text):
    cb = {k: t for k, _title, t in _chapter_names(before_text)}
    ca = {k: t for k, _title, t in _chapter_names(after_text)}
    keys = sorted(set(cb) | set(ca))
    out = []
    for k in keys:
        b = cb.get(k, "")
        a = ca.get(k, "")
        mb, ma = analyze(b), analyze(a)
        sa = _align_sentences(b, a)
        cs = _sim(_wsnorm(strip_body(b)), _wsnorm(strip_body(a)))
        out.append({
            "chapter": k, "hanzi_before": mb["hanzi"], "hanzi_after": ma["hanzi"],
            "delta_pct": (round((ma["hanzi"] - mb["hanzi"]) / mb["hanzi"] * 100, 1)
                          if mb["hanzi"] else None),
            "char_similarity": round(cs, 3),
            "new_ratio_after": sa["new_ratio_after"],
            "exact_ratio_after": sa["exact_ratio_after"],
            "changed": bool(_wsnorm(b) != _wsnorm(a)),
        })
    return out


def _char_similarity(before_text, after_text):
    a = _wsnorm(strip_body(before_text))
    b = _wsnorm(strip_body(after_text))
    if not a or not b:
        return 0.0
    return round(difflib.SequenceMatcher(None, a, b, autojunk=True).ratio(), 3)


def _sentence_attributions(before_text, after_text, sres):
    """句子级归因：重复/模板/时间锚/标点字体 + 句级动作。"""
    counts, examples = {}, {}
    def add(tag, n=1, ex=""):
        if not n:
            return
        counts[tag] = counts.get(tag, 0) + n
        if ex and len(examples.get(tag, [])) < 3:
            examples.setdefault(tag, []).append(_snippet(ex, 80))
    for c in sres.get("changes") or []:
        for t in c.get("tags") or []:
            add(t, 1, c.get("before") or c.get("after"))
        if c["kind"] in ("合并", "拆分", "移动", "移动改写"):
            add(c["kind"], 1, c.get("before") or c.get("after"))
    sb = Counter(_snorm(s) for s in _sentences(before_text)
                 if count_cn_words(s) >= 8)
    sa = Counter(_snorm(s) for s in _sentences(after_text)
                 if count_cn_words(s) >= 8)
    rep = sum(max(0, sb[k] - sa.get(k, 0)) for k, c in sb.items() if c >= 2)
    if rep:
        ex = next((k for k, c in sb.items() if c >= 2 and sa.get(k, 0) < c), "")
        add("删复述", rep, ex)
    gb = Counter(_ngrams_cjk(strip_body(before_text), 6))
    ga = Counter(_ngrams_cjk(strip_body(after_text), 6))
    tmpl = []
    for g, c in gb.items():
        if c >= 3 and ga.get(g, 0) < c:
            tmpl.append((g, c, ga.get(g, 0)))
    if tmpl:
        tmpl.sort(key=lambda x: -(x[1] - x[2]))
        add("模板句", sum(x[1] - x[2] for x in tmpl),
            "、".join("%s×%d→%d" % (g, c, a) for g, c, a in tmpl[:3]))
    tb = len(_TIME_RE.findall(strip_body(before_text)))
    ta = len(_TIME_RE.findall(strip_body(after_text)))
    if ta > tb:
        add("新增时间锚", ta - tb, "时间锚 %d → %d" % (tb, ta))
    elif tb > ta:
        add("删除时间锚", tb - ta, "时间锚 %d → %d" % (tb, ta))
    # 标点/版式：只给可数的差异，不猜
    for tag, pat in (
            ("标点字体", r'["\u300c\u300d]'),
            ("结构残留", r"[*（(]\\s*(?:第\\s*[0-9一二三四五六七八九十]+\\s*章?\\s*)?(?:完|终|结束)\\s*[）)]")):
        b = len(re.findall(pat, strip_body(before_text)))
        a = len(re.findall(pat, strip_body(after_text)))
        if b != a:
            add(tag, abs(b - a), "改前 %d → 改后 %d" % (b, a))
    # 称谓/专名候选：只给频次变化证据，不直接断言改了什么
    vb = Counter(re.findall(r"[\u4e00-\u9fff]{2,3}", strip_body(before_text)))
    va = Counter(re.findall(r"[\u4e00-\u9fff]{2,3}", strip_body(after_text)))
    shift = []
    for term in set(vb) | set(va):
        cb, ca = vb.get(term, 0), va.get(term, 0)
        if max(cb, ca) >= 5 and abs(cb - ca) >= 3:
            shift.append((term, cb, ca))
    if shift:
        shift.sort(key=lambda x: -abs(x[1] - x[2]))
        add("称谓/专名变化", len(shift),
            "、".join("%s %d→%d" % x for x in shift[:5]))
    out = []
    for tag, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])):
        out.append({"tag": tag, "count": n,
                    "examples": examples.get(tag, []),
                    "fix": STRUCT_FIX.get(tag, "")})
    return out


def anchor_candidates(result, limit=5):
    """从审计结果里提回归锚候选：删除的整句建议 must_not_exist。"""
    out = []
    for c in (result.get("sentence_audit") or {}).get("changes") or []:
        if c.get("kind") == "删除句":
            t = str(c.get("before") or "").strip()
            if count_cn_words(t) >= 6 and t not in [x["text"] for x in out]:
                out.append({"text": t[:120], "kind": "must_not_exist",
                            "source": "rewrite_audit"})
                if len(out) >= limit:
                    break
    return out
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

    m_before, m_after = _metrics_full(before_text), _metrics_full(after_text)
    criteria = _criteria(m_before, m_after, attributions)
    sres = _align_sentences(before_text, after_text)
    sres["char_similarity"] = _char_similarity(before_text, after_text)
    sres["attributions"] = _sentence_attributions(before_text, after_text, sres)
    # 句级归因也能变成下一版写作规则（只取 ≥2 次；已有段落级同 id 的不重复）
    have_ids = {c["id"] for c in criteria}
    for a in sres["attributions"]:
        if a["count"] < 2:
            continue
        rid = "R-句-%s" % a["tag"]
        if rid in have_ids or a["tag"] in ("新增句", "删除句", "合并", "拆分",
                                            "移动", "移动改写", "重述"):
            continue
        fix = a.get("fix") or "这条在改稿里反复出现；下一版写作先避开它，作者自己判断要不要立为规矩。"
        ex = (a.get("examples") or [""])[0]
        criteria.append({
            "id": rid,
            "rule": "改稿里“%s”出现 %d 次：%s" % (a["tag"], a["count"], fix),
            "basis": "%s × %d" % (a["tag"], a["count"]),
            "example": "样例：%s" % ex,
        })
        have_ids.add(rid)
    chapter_stats = _chapter_stats(before_text, after_text)

    notes = []
    if not pb or not pa:
        notes.append("有一侧是空的：没有改动可判。")
    if m_after["hanzi"] and m_before["hanzi"]:
        pct = (m_after["hanzi"] - m_before["hanzi"]) / float(m_before["hanzi"]) * 100
        if abs(pct) < 1:
            notes.append("两稿字数几乎一样：这次改动是**换写法**，不是增删。")
    notes.append("只比字面：同义改写记成“重述”，不猜意图；.docx 可直接读（只读原件）。")
    if sres.get("merged_count") or sres.get("split_count"):
        notes.append("句级对齐识别到合并 %d 处 / 拆分 %d 处（不按纯删除算）。"
                     % (sres.get("merged_count", 0), sres.get("split_count", 0)))
    if sres.get("moved_count"):
        notes.append("有 %d 个句子在稿中换了位置（标为“移动”，不是删了重写）。"
                     % sres["moved_count"])

    return {
        "ok": True,
        "name": str(name or ""),
        "metrics": {"before": m_before, "after": m_after},
        "sentence_audit": sres,
        "chapter_stats": chapter_stats,
        "paragraphs": {"before": len(pb), "after": len(pa)},
        "changes": changes,
        "change_count": len(changes),
        "changed_paragraphs": len({c["before_idx"] for c in changes if c["before_idx"] is not None}),
        "attributions": attributions,
        "attributions_sentence": sres["attributions"],
        "criteria": criteria,
        "notes": notes,
        "rule": "判据来自你自己的改动；草案不自动写进 writing_rules.md；"
                "作者在墨坊手改或导入 Word 时，回执自动落 data/review/。",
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
    sa = d.get("sentence_audit") or {}
    if sa:
        lines.append(
            "  句级：旧句 %d → 新句 %d · 改后逐字保留 %.1f%% · 新句占比 %.1f%% · "
            "0.8 宽松匹配 %.1f%% · 合并 %d / 拆分 %d / 移动 %d"
            % (sa.get("before_count", 0), sa.get("after_count", 0),
               float(sa.get("exact_ratio_after") or 0) * 100,
               float(sa.get("new_ratio_after") or 0) * 100,
               float(sa.get("matched_08_ratio_after") or 0) * 100,
               sa.get("merged_count", 0), sa.get("split_count", 0),
               sa.get("moved_count", 0)))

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
    for a in d.get("attributions_sentence") or []:
        if a["tag"] in ("新增句", "删除句", "合并", "拆分", "移动", "移动改写"):
            continue
        if any(x["tag"] == a["tag"] for x in d.get("attributions") or []):
            continue
        lines.append("  · [句级] %s × %d" % (a["tag"], a["count"]))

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


# ---------------------------------------------------------------- 过程稿序列
def _series_files(source):
    p = Path(source)
    if p.is_file():
        return [p]
    if not p.is_dir():
        raise ValueError("路径不存在：%s" % p)
    files = [f for f in sorted(p.rglob("*"))
             if f.is_file() and f.suffix.lower() in SUFFIXES]
    if not files:
        raise ValueError("目录里没有 %s：%s" % (" / ".join(SUFFIXES), p))
    return files


def _edit_volume(before_text, after_text):
    """字符级编辑量（ins+del 字符数，与 OB35 报告同口径）。"""
    a, b = _wsnorm(before_text), _wsnorm(after_text)
    if not a or not b:
        return len(a) + len(b)
    sm = difflib.SequenceMatcher(None, a, b, autojunk=True)
    vol = 0
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag != "equal":
            vol += (i2 - i1) + (j2 - j1)
    return vol


def audit_series(source, name=""):
    """过程稿目录 / 多份快照：逐轮审计 + 识别“下一轮回退”。"""
    files = _series_files(source)
    if len(files) < 2:
        raise ValueError("至少需要 2 个快照才谈得上改稿：%s" % source)
    texts, labels = [], []
    for f in files:
        if f.suffix.lower() == ".docx":
            from import_docx import extract_text
            texts.append(extract_text(f))
        else:
            texts.append(f.read_text(encoding="utf-8", errors="replace"))
        labels.append(str(f))
    rounds, reverts = [], []
    prev_before = None
    prev_after = None
    prev_edit = 0
    for k in range(1, len(texts)):
        b, a = texts[k - 1], texts[k]
        r = audit(b, a, name=name)
        row = {
            "round": k,
            "before": labels[k - 1],
            "after": labels[k],
            "metrics": r["metrics"],
            "sentence": {kk: v for kk, v in (r.get("sentence_audit") or {}).items()
                         if kk not in ("changes", "attributions")},
            "sentence_audit": {kk: v for kk, v in (r.get("sentence_audit") or {}).items()
                               if kk != "changes"},
            "chapter_stats": r.get("chapter_stats") or [],
            "attributions_sentence": r.get("attributions_sentence") or [],
            "criteria": r.get("criteria") or [],
            "edit_volume": _edit_volume(b, a),
            "reverted": False,
            "revert_ratio": None,
        }
        if prev_before is not None:
            sim = _char_similarity(prev_before, a)
            diff_prev = _char_similarity(prev_before, prev_after)
            # 上一轮改过（prev_after 与 prev_before 不同），这一轮又改回上一状态
            if sim >= 0.99 and diff_prev < 0.98:
                row["reverted"] = True
                row["revert_ratio"] = sim
                row["revert_prev_edit_volume"] = prev_edit
                reverts.append({
                    "round": k, "before": labels[k - 2], "after": labels[k],
                    "ratio": sim, "prev_round": k - 1,
                    "prev_edit_volume": prev_edit,
                    "note": "第 %d 轮改过之后，第 %d 轮几乎整轮回退（相似度 %.4f）"
                            % (k - 1, k, sim),
                })
        rounds.append(row)
        prev_before, prev_after, prev_edit = b, a, row["edit_volume"]
    return {
        "ok": True,
        "source": str(source),
        "name": str(name or ""),
        "files": labels,
        "round_count": len(rounds),
        "rounds": rounds,
        "reverts": reverts,
        "total_edit_volume": sum(r["edit_volume"] for r in rounds),
        "revert_count": len(reverts),
    }


# ---------------------------------------------------------------- 回执与学习回路
def build_receipt(result, source="manual_edit", chapter=None, name=""):
    """把审计结果压成“本轮改了什么/改了多少/返工/下一版规则”回执。"""
    sa = result.get("sentence_audit") or {}
    sa_counts = {k: sa.get(k) for k in (
        "before_count", "after_count", "exact_ratio_after", "new_ratio_after",
        "matched_08_ratio_after", "rewrite_after", "new_after",
        "removed_before", "locked_ratio", "moved_count", "merged_count",
        "split_count")}
    what = []
    for a in (result.get("attributions_sentence") or [])[:12]:
        what.append({"tag": a["tag"], "count": a["count"],
                     "examples": a.get("examples") or []})
    next_rules = list(result.get("criteria") or [])
    # 只把句级归因里出现 ≥2 次、且不是结构动作的，作为候选规则
    for a in (result.get("attributions_sentence") or []):
        if a["count"] < 2:
            continue
        rid = "R-句-%s" % a["tag"]
        if any(c.get("id") == rid for c in next_rules):
            continue
        if a["tag"] in ("新增句", "删除句", "合并", "拆分", "移动", "移动改写",
                        "重述", "整句删除"):
            continue
        next_rules.append({
            "id": rid,
            "rule": "改稿里“%s”出现 %d 次；下一版写作先避开这类写法。"
                    % (a["tag"], a["count"]),
            "basis": "%s × %d" % (a["tag"], a["count"]),
            "example": "；".join(a.get("examples") or [])[:160],
        })
    changes = sa.get("changes") or []
    negative = []
    positive = []
    for c in changes:
        if c.get("kind") == "删除句" and c.get("before"):
            negative.append(c["before"])
        elif c.get("kind") == "逐字保留" and c.get("after"):
            positive.append(c["after"])
    return {
        "version": 1,
        "at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "source": str(source or ""),
        "chapter": chapter,
        "name": str(name or result.get("name") or ""),
        "how_much": {
            "hanzi": {"before": (result["metrics"]["before"].get("hanzi")),
                      "after": (result["metrics"]["after"].get("hanzi"))},
            "paragraphs": result.get("paragraphs"),
            "sentence": sa_counts,
            "char_similarity": sa.get("char_similarity"),
            "chapter_stats": result.get("chapter_stats") or [],
        },
        "what": what,
        "rework": {
            "moved": sa.get("moved_count", 0),
            "merged": sa.get("merged_count", 0),
            "split": sa.get("split_count", 0),
            "removed": sa.get("removed_before", 0),
            "new": sa.get("new_after", 0),
            "short_note": "移动/合并/拆分是重排，不等于删掉重写",
        },
        "next_rules": next_rules,
        "anchor_candidates": anchor_candidates(result),
        "negative_sentences": negative[:8],
        "retained_sentences": positive[:8],
        "changes": {
            "before_sentences": sa.get("before_count"),
            "after_sentences": sa.get("after_count"),
        },
        "rule": "回执只报告，不改正文、不自动写写作规则。",
    }


def write_receipt(root, result, source="manual_edit", chapter=None, name=""):
    receipt = build_receipt(result, source=source, chapter=chapter, name=name)
    rootp = Path(root)
    d = rootp / RECEIPTS_REL
    d.mkdir(parents=True, exist_ok=True)
    sig = hashlib.sha256(
        (str(receipt.get("name") or "") + str(receipt["at"])).encode("utf-8")
    ).hexdigest()[:6]
    p = d / ("%s_%s.json" % (time.strftime("%Y%m%d_%H%M%S"), sig))
    text = json.dumps(receipt, ensure_ascii=False, indent=2) + "\n"
    write_text(p, text)
    # 最近一份（只读汇总学习回路用）
    latest = rootp / LATEST_REL
    latest.parent.mkdir(parents=True, exist_ok=True)
    write_text(latest, text)
    return p, receipt


def receipt_from_text(root, before_text, after_text, source="manual_edit",
                      chapter=None, name=""):
    """作者手改 / 外部导入后调用：审计 + 自动落回执。返回 {path, receipt}。"""
    if not str(before_text).strip() and not str(after_text).strip():
        return None
    result = audit(before_text or "", after_text or "", name=name)
    p, receipt = write_receipt(root, result, source=source, chapter=chapter, name=name)
    return {"path": str(p), "receipt": receipt, "audit": result}


def _read_receipts(root, limit=5):
    d = Path(root) / RECEIPTS_REL
    if not d.is_dir():
        return []
    files = sorted([f for f in d.glob("*.json") if f.is_file()],
                   key=lambda f: f.stat().st_mtime, reverse=True)[:limit]
    out = []
    for f in files:
        try:
            data = json.loads(read_text(f))
        except Exception:                                      # noqa: BLE001
            continue
        if isinstance(data, dict):
            data["_file"] = str(f)
            out.append(data)
    return out


def learning_digest(root, limit=5):
    """把最近改稿回执汇总给写作任务书/声纹画像/回归锚候选消费。"""
    receipts = _read_receipts(root, limit=limit)
    rules, negatives, anchors, positives = [], [], [], []
    seen_r, seen_n, seen_a = set(), set(), set()
    for r in receipts:
        for rule in r.get("next_rules") or []:
            key = str(rule.get("rule") or "")
            if key and key not in seen_r:
                seen_r.add(key)
                rules.append(dict(rule, from_receipt=r.get("_file", "")))
        for s in r.get("negative_sentences") or []:
            if s not in seen_n:
                seen_n.add(s)
                negatives.append(s)
        for s in r.get("retained_sentences") or []:
            if s not in seen_n:
                seen_n.add(s)
                positives.append(s)
        for a in r.get("anchor_candidates") or []:
            key = str(a.get("text") or "")
            if key and key not in seen_a:
                seen_a.add(key)
                anchors.append(a)
    return {
        "ok": True, "receipts": [r.get("_file") for r in receipts],
        "rules": rules[:20],
        "negative_sentences": negatives[:15],
        "retained_sentences": positives[:15],
        "anchor_candidates": anchors[:10],
    }


def prompt_block(root, limit=3, max_chars=900):
    """给写作任务书/声纹画像注入的“上一版改稿回学习”块；无回执返回空串。"""
    digest = learning_digest(root, limit=limit)
    if not digest.get("receipts"):
        return ""
    lines = ["## 上一版改稿回执（作者自己的删改；只提示少犯什么，不是硬闸）", ""]
    for rule in (digest.get("rules") or [])[:8]:
        t = "[%s] %s" % (rule.get("id") or "", rule.get("rule") or "")
        if rule.get("example"):
            t += "（如：%s）" % rule["example"][:60]
        lines.append("- " + t.strip())
    if digest.get("negative_sentences"):
        lines.append("")
        lines.append("被作者删掉的句子（负样本，只提醒别写成这样）：")
        for s in digest["negative_sentences"][:3]:
            lines.append("- " + str(s)[:80])
    out = "\n".join(lines)
    return out[:max_chars]


def negative_for_voice(root, limit=10):
    d = learning_digest(root, limit=5)
    return (d.get("negative_sentences") or [])[:limit]


def render_series(d):
    d = d or {}
    lines = ["[rewrite-audit] 过程稿序列：%s（%d 轮 / %d 个快照）"
             % (d.get("source") or "?", d.get("round_count", 0),
                len(d.get("files") or []))]
    lines.append("累计字符编辑量：%d" % (d.get("total_edit_volume") or 0))
    if d.get("reverts"):
        lines.append("发现回退：")
        for r in d["reverts"]:
            lines.append("  · 第 %d 轮：改后与第 %d 轮前几乎一样（相似度 %.4f）"
                         % (r["round"], r["round"] - 2, r["ratio"]))
    for row in d.get("rounds") or []:
        sa = row.get("sentence") or {}
        m = row.get("metrics") or {}
        mb, ma = m.get("before") or {}, m.get("after") or {}
        lines.append(
            "  %2d. 汉字 %d → %d · 句 %d → %d · 新句 %.1f%% · 逐字保留 %.1f%% · "
            "编辑量 %d%s"
            % (row.get("round"), mb.get("hanzi", 0), ma.get("hanzi", 0),
               sa.get("before_count", 0), sa.get("after_count", 0),
               float(sa.get("new_ratio_after") or 0) * 100,
               float(sa.get("exact_ratio_after") or 0) * 100,
               row.get("edit_volume", 0),
               " · 回退" if row.get("reverted") else ""))
    return "\n".join(lines)
