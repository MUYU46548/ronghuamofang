# -*- coding: utf-8 -*-
"""AI 腔确定性扫描（零 token，只报告不改写）。

## 为什么要有这一层

“去 AI 腔”此前只是一句写进任务书的提示词（`rewrite_studio` 的 dehumanize 模式）：
模型照不照做，没有任何依据可查；作者也只能凭感觉说“这段像 AI 写的”。
2026-11-07 作者点名“去 AI 腔你自己造样本” —— 样本不是拿来看的，是用来**校准检测**的。

## 五个特征（阈值由 `examples/samples/ai_voice/` 的对照样本校准）

| code | 查什么 | 为什么它在 |
|---|---|---|
| `explain_narration` | “她感到 / 他意识到 / 我明白”这类**解释性旁白** | 好的写法让动作与对话自己说话，旁白是把结论塞给读者 |
| `universal_adjective` | 莫名 / 一丝 / 淡淡 / 微微 / 悄然 / 格外 一类**万能修饰** | 它们可以贴在任何名词前，等于什么都没写 |
| `symmetry` | “不是……而是……” / “并非……而是……” | 对称句式连用是典型的模型腔 |
| `cliche_phrase` | “在这个……时代 / 值得注意的是 / 总而言之 / 生活就是这样” | 模板套话，换任何一本书都成立 |
| `aphorism_ending` | 段末一句短句，且落在抽象名词上（人生 / 成长 / 命运 / 意义） | “每段都收在一个金句上”是模型最稳定的习惯 |

## 纪律（与同质化检测同一条）

- **只报告，不改写、不阻断、不算分**：误报的成本是作者多看一眼，漏报的成本是烂稿静默通过。
- 命中是**证据**，不是结论：报告里给原文片段，作者自己判断打没打中。
- 阈值只在 `THRESHOLDS` 一处；改阈值先跑 `tests/unit/test_ai_voice.py`（对照样本必须仍然分开）。
"""
from __future__ import annotations

import re
from pathlib import Path

# 判定线：命中 ≥2 类才算“疑似”（单类命中在正常中文里也可能出现：
# 一个人物真的“意识到”某件事并不等于 AI 腔）。
THRESHOLDS = {"suspect_feature_count": 2, "max_hits_per_feature": 30}

FEATURES = [
    {"code": "explain_narration", "label": "解释性旁白",
     "hint": "把“她感到/他意识到”换成动作或对话，让读者自己得出",
     "re": re.compile(r"[他她它我][感到觉]?(到)?(一阵|一种|一丝|几分)?"
                      r"(感到|意识到|明白过来|明白了|懂得了|发现原?来?|觉得)")},
    {"code": "universal_adjective", "label": "万能修饰词",
     "hint": "莫名 / 一丝 / 淡淡 / 微微 这类词可以贴在任何名词前，等于没写",
     "re": re.compile(r"(莫名的?|一丝|一抹|淡淡的?|微微|缓缓地?|静静地?|深深地?|"
                      r"悄悄地?|轻轻地?|悄然|格外|不禁|不由得)")},
    {"code": "symmetry", "label": "对称排比句",
     "hint": "“不是……而是……”连用是模型腔；拆成两句具体的话",
     "re": re.compile(r"(不是[^。！？\n]{1,24}而是|并非[^。！？\n]{1,24}而是|"
                      r"既[^。！？\n]{1,16}又[^。！？\n]{1,16})")},
    {"code": "cliche_phrase", "label": "模板套话",
     "hint": "换任何一本书都成立的句子，删掉不影响任何东西",
     "re": re.compile(r"(在这个[^。！？\n]{0,12}的时代|值得注意的是|总而言之|"
                      r"不难发现|让我们|某种意义上|生活就是这样|注定是不平凡的|"
                      r"由此可见|综上所述)")},
]

# 段末金句：短句 + 抽象名词。单独一条规则（需要看段落边界，不是整篇正则）。
APHORISM = re.compile(r"(人生|命运|生活|成长|勇气|孤独|时间|意义|真相|自由|爱|"
                       r"世界|选择|告别|开始|结束)")
SENT_SPLIT = re.compile(r"[。！？!?…]+")
MAX_APHORISM_LEN = 24
#: 作者声纹基线会盯的慎用词（与 author_voice 同一份清单）
WATCH_WORDS = ("然后", "是因为", "某种", "不是", "而是", "沉默", "仿佛",
               "似乎", "微微", "淡淡", "缓缓", "突然", "终于")

# —— 篇章层：密度型指标（2026-11-28，用作者真实改稿实测校准）——
#
# 为什么单独一组、且**不进 suspect 判定线**：
# 这两条不是"某句话像 AI"，而是"整篇的说话习惯"。
# 用作者的真实改稿样本（视频月报 v1→v2，正文 1164→954 汉字）实测：
#
#   冒号（每千字）  AI 稿 9.5  →  作者稿 0.0   （全删）
#   阿拉伯数字      AI 稿 41 处 →  作者稿 11 处 （删 73%）
#
# 冒号是"先抛结论再解释 / 列举 / 引出下文"的标点，密度高说明通篇在
# "解释自己刚说的话"——这是口头汇报腔，不是叙述。作者一个都不留。
# 数字密度高则是"用数据撑场面"：提交次数、代码行数这类对读者无意义的量化。
#
# 阈值取"作者稿的两倍"作为警告线。
# 实测基准（作者真实改稿，正文口径）：
#   冒号   AI 稿 11 个 / 1164 字 = 9.5 个每千字 → 作者稿 0 个 / 954 字 = 0.0
#   数字   AI 稿 41 处（每 300 字 10.6）        → 作者稿 11 处（每 300 字 3.5）
# 所以线定在冒号 4.0/千字、数字每 300 字 22 处 —— 都远低于 AI 稿、高于作者稿，
# 命中说明"比作者正常水平还密一倍以上"。
#
# ⚠️ 只算正文：附录 / 表格里的冒号是格式需要（表格表头、定义列举），
# 混进来会把"结构规范"误报成"汇报腔"。调用方应传正文（不含附件）。
DENSITY_MIN_CHARS = 300
DENSITY_LIMITS = {
    "colon_per_kchar": 4.0,      # 每千汉字冒号数（AI 9.5 / 作者 0.0）
    # 数字：AI 10.6 / 作者 3.5。线定 7.0 —— 比作者高一倍、比 AI 稿低，
    # 才抓得到东西。原来定 22 是"只抓极端"，实测 AI 稿都够不到，等于虚设。
    "digits_per_300": 7.0,
}


def scan_density(text: str) -> dict:
    """篇章层密度指标：冒号密度、数字密度。返回证据，不下结论。

    输入应是**正文**（不含附录 / 表格 / 出处）。附录里的冒号是格式需要。
    """
    han = re.sub(r"[^\u4e00-\u9fff]", "", text or "")
    n = len(han)
    if n < DENSITY_MIN_CHARS:
        return {"applicable": False, "chars": n,
                "note": "样本不足 %d 汉字，密度类指标不可靠，不判" % DENSITY_MIN_CHARS}
    colons = (text or "").count("：")
    digits = len(re.findall(r"\d[\d,]*", text or ""))
    per_k = colons / n * 1000
    digits_norm = digits / n * DENSITY_MIN_CHARS
    out = {
        "applicable": True, "chars": n,
        "colons": colons, "colon_per_kchar": round(per_k, 2),
        "digits": digits, "digits_per_300": round(digits_norm, 1),
        "flags": [],
    }
    if per_k > DENSITY_LIMITS["colon_per_kchar"]:
        out["flags"].append({
            "code": "high_colon",
            "label": "冒号密度偏高",
            "detail": "每千字 %.1f 个冒号（作者实测正文为 0）。"
                      "冒号多说明通篇在“先抛结论再解释”，是汇报腔不是叙述" % per_k,
        })
    if digits_norm > DENSITY_LIMITS["digits_per_300"]:
        out["flags"].append({
            "code": "high_digits",
            "label": "数字密度偏高",
            "detail": "%d 处阿拉伯数字（每 300 字 %.1f 处，作者实测 3.5）"
                      "。提交数 / 代码行数这类数字对读者通常没有意义" % (digits, digits_norm),
        })
    return out


#: 趋势判定窗口：连续这么多章都不降，才算“越写越像 AI”。
#: 为什么不是 2：两章一升一平太容易是噪声（改了一章对白就变了）。
#: 为什么不是全书均值：均值会把“前 3 章干净、8–12 章一路变脏”平均掉，
#: 而后者才是真问题 —— 连续编号的章是同一支笔写的，趋势比均值更能说明事。
TREND_WINDOW = 3


def trend(scans, chapters=None):
    """连续 N 章的 AI 腔密度趋势：**只报恶化，不报合格**。

    ## 为什么要有它（2026-12-07）

    `scan_density` 早就能算冒号/数字密度，`nfctl cliche` 也能逐章跑，
    但**没有进任何门**：第 4 章比第 3 章更糟，没人拦。

    ## 判据（三条，都得说清“不是猜”）

    1. 取最近 `TREND_WINDOW` 个**可用**的章（`applicable=True`；样本不足的章节剔除，不硬凑）；
    2. 命中数（flags 条数）**严格递增**才算恶化 —— 平着不动不算；
    3. 不足 `TREND_WINDOW` 章 → `worsening=None`（判不了），**绝不返回 False 冒充“没问题”**。

    参数：
        scans: `[scan_density(...) 的返回值, ...]`，按章序
        chapters: 对应章号（可选，只用于报告点名）

    返回 `{worsening, chapters, counts, text, window}`：
        worsening: True=恶化 / False=没恶化 / None=样本不足判不了
    """
    chapters = list(chapters or [])
    rows = []
    for i, s in enumerate(scans or []):
        if not (s or {}).get("applicable"):
            continue
        rows.append({
            "chapter": chapters[i] if i < len(chapters) else (i + 1),
            "hits": len(s.get("flags") or []),
            "colon_per_kchar": s.get("colon_per_kchar"),
            "digits_per_300": s.get("digits_per_300"),
        })

    win = TREND_WINDOW
    if len(rows) < win:
        return {
            "worsening": None,
            "window": win,
            "chapters": [r["chapter"] for r in rows],
            "counts": [r["hits"] for r in rows],
            "text": ("可用章数 %d，不够连续 %d 章 —— 这一段趋势判不了"
                     "（判不了 ≠ 合格）。" % (len(rows), win)),
        }

    tail = rows[-win:]
    counts = [r["hits"] for r in tail]
    # **严格递增**才算恶化；持平不算（改了文风但没改掉，与“越来越糟”是两回事）
    rising = all(counts[i] < counts[i + 1] for i in range(win - 1))
    if not rising:
        worst = max(counts) if counts else 0
        if worst == 0:
            text = "最近 %d 章都没有命中 AI 腔特征 —— 这一段是干净的（仍然只是证据，不是评分）。" % win
        else:
            text = ("最近 %d 章命中数没有持续上升（%s）—— 没看出越写越像 AI 的趋势。"
                    % (win, " → ".join(str(c) for c in counts)))
    else:
        text = ("最近 %d 章 AI 腔命中数持续上升（%s）—— 这一段在**越写越像 AI**，"
                "建议抽读一次，看是不是又回去用冒号解释、用数字撑场面了。"
                "只提示抽样，不判合格。" % (win, " → ".join(str(c) for c in counts)))
    return {
        "worsening": bool(rising),
        "window": win,
        "chapters": [r["chapter"] for r in tail],
        "counts": counts,
        "rows": tail,
        "text": text,
    }


# —— 句法层：读不通的句子（2026-11-14，用作者给的三条真例子校准）——
#
# 与腔调层的五类**分开算**：腔调是“像 AI 写的”，读不通是“一句也没读懂”。
# 两者混进同一个数字，作者不知道该改文风还是改句子，所以这一组**不进 suspect 判定线**。
#
# 能力边界（如实写在这里，别让下一个人以为它万能）：
# 只抓**结构缺件**（没头没尾的碎句 / 引介语后面没有主句）。语义讲不通
# （例：“两条腿都已有主”）要读懂上下文才判得了，确定性规则不判 ——
# 那条落在判定器的“极短独立段”与人工抽样里，不在这里假装能测。
ANSWERS = {"嗯", "是", "好", "行", "不", "对", "啊", "哦", "喂", "唉", "呃"}
FRAGMENT_MAX = 2          # 单字/两字独立成句才可疑（更长的省略句在中文里是常态）
CJK_ONLY = re.compile(r"^[\u4e00-\u9fff]+$")
ANY_QUOTE = re.compile(r"[“”‘’\"]")
DANGLING_RE = re.compile(r"^(包括|除了|除去|至于|关于|对于|就)[^，,。！？]{0,20}[，,]")
DANGLING_TAIL_MAX = 10
SUBJECT_WORDS = re.compile(r"(他|她|它|我|你|们|谁|人|咱)")
LEADING_ADVERB = "也都就才便还"
UNREADABLE_LABELS = {
    "fragment_sentence": ("碎句（没头没尾）",
                          "这句单独成句，但读不出谁做了什么；补出主语和动作，或并回上一句"),
    "dangling_connector": ("半句话（引介语之后没有主句）",
                           "“包括 / 除了 / 对于……”后面要跟一个完整的主句，别让它悬着"),
}


def _paragraphs(text):
    return [p.strip() for p in re.split(r"\n\s*\n", text or "") if p.strip()]


def scan_unreadable(text):
    """句法层：结构缺件的候选句。**只报句子，不改写、不进 suspect 判定线。**

    ## 三条护栏（每条都对应一个误报源）

    1. **只看 ≥2 句的段落**：一句成段的是标题、署名、刻意的强调，不是“读不通”。
       （书信体的落款“妹”就是一句成段 —— 不加这条，样本会当场误报。）
    2. **跳过带引号的句子**：对白里人物只答一个字是人物的事，不是作者行文的问题。
    3. **半句话要求“后半句以也/都/就/才/便/还开头、无主语、无完成态”**：
       “至于钱，以后再说”这类正常省略句被挡在外面。
    """
    found = {"fragment_sentence": [], "dangling_connector": []}
    for p in _paragraphs(text or ""):
        sents = [s.strip() for s in re.split(r"[。！？!?…\n]", p) if s.strip()]
        # 段内必须有真正的句末标点：署名 / 日期 / 地址块是靠换行排版的短行
        # （书信落款“妹 / 十一月四日夜”），把它们当碎句是纯误报。
        if len(sents) < 2 or not re.search(r"[。！？!?…]", p):
            continue
        for s in sents:
            if ANY_QUOTE.search(s):
                continue
            if len(s) <= FRAGMENT_MAX and CJK_ONLY.match(s) and s not in ANSWERS:
                found["fragment_sentence"].append(s)
                continue
            m = DANGLING_RE.match(s)
            if not m:
                continue
            tail = s[m.end():].strip()
            if (0 < len(tail) <= DANGLING_TAIL_MAX and tail[0] in LEADING_ADVERB
                    and not SUBJECT_WORDS.search(tail) and "了" not in tail):
                found["dangling_connector"].append(s)
    return [{"code": code, "label": UNREADABLE_LABELS[code][0], "count": len(items),
             "samples": items[:5], "hint": UNREADABLE_LABELS[code][1]}
            for code, items in found.items() if items]


def _profile_active(profile):
    return bool(isinstance(profile, dict) and profile.get("active")
                and profile.get("ok", True) and profile.get("metrics"))


def _cjk_text(text):
    return re.sub(r"[^\u4e00-\u9fff]", "", text or "")


def _profile_hits(text, profile, base_hits, chars):
    """按本书作者基线判超出：只报“比作者平时还多”的部分。

    ## 为什么不是拿固定阈值判作者

    作者自己就常用“微微”“淡淡”，静态阈值会把作者原稿也判成 AI 腔。
    基线给的是**每千字频率**，所以同一段作者原文自比不会超线；
    生成的文本超基线 1.5 倍且至少多 1 次才算一类命中。
    """
    m = profile.get("metrics") or {}
    per = m.get("static_features_per_k") or {}
    hits = []
    for h in base_hits:
        b = float(per.get(h["code"]) or 0)
        exp = b * chars / 1000.0
        c = int(h.get("count") or 0)
        if c > exp * 1.5 and c - exp >= 1:
            hits.append(dict(h, baseline_per_k=round(b, 2),
                             expected=round(exp, 2), over=True))
    # 慎用词超过基线
    cb = m.get("cautious_per_k") or {}
    caut = []
    for w in WATCH_WORDS:
        b = float(cb.get(w) or 0)
        a = text.count(w) / max(chars, 1) * 1000.0
        if a > 0 and a > max(b * 2, b + 1.0):
            caut.append({
                "word": w, "count": text.count(w),
                "baseline_per_k": round(b, 2), "actual_per_k": round(a, 2),
            })
    if caut:
        hits.append({
            "code": "cautious_word", "label": "慎用词超出作者基线",
            "count": len(caut),
            "samples": ["%s×%d（基线 %.1f/千字，本文 %.1f/千字）"
                        % (x["word"], x["count"], x["baseline_per_k"],
                           x["actual_per_k"]) for x in caut[:5]],
            "hint": "这些词作者平时用得少，不是禁用；超基线只提示回看，不自动替换",
            "over": True, "detail": caut,
        })
    # 6-gram 复读：>3 次且不是作者自己反复用的那几条
    cjk = _cjk_text(text)
    counts = {}
    for i in range(max(0, len(cjk) - 5)):
        g = cjk[i:i + 6]
        counts[g] = counts.get(g, 0) + 1
    allowed = {x["gram"] for x in (m.get("top_6grams") or [])}
    tmpl = [(g, c) for g, c in counts.items() if c > 3 and g not in allowed]
    tmpl.sort(key=lambda x: -x[1])
    if tmpl:
        hits.append({
            "code": "repeat_6gram", "label": "六字复读",
            "count": len(tmpl),
            "samples": ["%s×%d" % (g, c) for g, c in tmpl[:5]],
            "hint": "同一 6-gram 在一篇里出现 >3 次（作者自己常用词已在基线里放过）；"
                    "读一遍看是不是模板句重复",
            "over": True,
        })
    # 段首主语重复率超过作者基线
    paras = _paragraphs(text)
    openings = [_cjk_text(p)[:2] for p in paras if len(_cjk_text(p)) >= 2]
    rate = (sum(1 for i in range(1, len(openings))
                if openings[i] == openings[i - 1]) / max(len(openings) - 1, 1)
            if len(openings) > 1 else 0.0)
    brate = float(m.get("para_opening_repeat_rate") or 0)
    if len(openings) > 1 and rate >= 0.3 and rate > max(brate + 0.15, brate * 1.5):
        from collections import Counter
        top = Counter(openings).most_common(5)
        hits.append({
            "code": "same_subject_opening", "label": "段首主语重复",
            "count": len(openings),
            "samples": ["%s×%d" % (t, c) for t, c in top],
            "hint": "相邻段首反复用同一主语开头（本文 %.0f%%，作者基线 %.0f%%）；"
                    "不判定对错，只提示换个起笔" % (rate * 100, brate * 100),
            "over": True, "rate": round(rate, 2), "baseline_rate": brate,
        })
    # 密度：按作者基线，无基线时沿用固定阈值
    density = scan_density(text)
    if density.get("applicable") and "_colon_per_kchar" in per:
        bc = float(per.get("_colon_per_kchar") or 0)
        bd = float(per.get("_digits_per_300") or 0)
        flags = []
        if bc > 0 or density["colon_per_kchar"] > 1.0:
            if density["colon_per_kchar"] > max(bc * 2, bc + 1.0):
                flags.append({
                    "code": "high_colon", "label": "冒号密度超出作者基线",
                    "detail": "每千字 %.1f 个冒号（作者基线 %.1f）—— "
                              "作者平时不用冒号解释，超额只提示回看"
                              % (density["colon_per_kchar"], bc),
                })
        if density["digits_per_300"] > max(bd * 2, bd + 2.0):
            flags.append({
                "code": "high_digits", "label": "数字密度超出作者基线",
                "detail": "每 300 字 %.1f 处阿拉伯数字（作者基线 %.1f）"
                          % (density["digits_per_300"], bd),
            })
        density = dict(density, flags=flags,
                       baseline={"colon_per_kchar": bc, "digits_per_300": bd})
    return hits, density


def scan_text(text, profile=None):
    """扫一段正文。返回命中清单与“疑似”结论（只有报告，不含改写建议的正文）。

    `profile`：`utils.author_voice` 的作者声纹画像。给了且 `active` → 按**本书作者
    基线**判超额（同一段作者原文自比不会超线）；不给 → 旧静态行为完全不变。
    """
    text = text or ""
    hits = []
    for f in FEATURES:
        found = [m.group(0) for m in f["re"].finditer(text)]
        if found:
            hits.append({"code": f["code"], "label": f["label"],
                         "count": len(found), "samples": found[:5],
                         "hint": f["hint"]})
    # 段末金句：只看每段最后一句，且必须短
    aph = []
    for p in _paragraphs(text):
        sents = [s.strip() for s in SENT_SPLIT.split(p) if s.strip()]
        if not sents:
            continue
        last = sents[-1]
        if len(last) <= MAX_APHORISM_LEN and APHORISM.search(last):
            aph.append(last)
    if aph:
        hits.append({"code": "aphorism_ending", "label": "段末金句",
                     "count": len(aph), "samples": aph[:5],
                     "hint": "每段都收在一个道理上；让画面自己停住，不必总结"})
    profile_mode = _profile_active(profile)
    if profile_mode:
        chars = len(_cjk_text(text))
        prof_hits, prof_density = _profile_hits(text, profile, hits, chars)
        hits = prof_hits
        density_override = prof_density
    else:
        density_override = None
    kinds = len([h for h in hits if h["count"]])
    unreadable = scan_unreadable(text)
    # 篇章层密度（2026-11-28）：与上面五类**分开报**，不进 suspect 判定线。
    # 原因：那是"整篇的说话习惯"，不是"某句话像 AI"，混进同一个数字会让人
    # 不知道该改文风还是改句子（与 unreadable 分开算同一条纪律）。
    density = density_override if density_override is not None else scan_density(text)
    out = {
        "ok": True,
        # chars 只数汉字 —— 与 density / human_edit_rate 同一口径。
        # 原来用 len(text)（含标点空白），同一份稿子两个工具会报出不同字数。
        "chars": len(re.sub(r"[^\u4e00-\u9fff]", "", text or "")),
        "hits": [dict(h, count=min(h["count"], THRESHOLDS["max_hits_per_feature"]))
                 for h in hits],
        "feature_count": kinds,
        "suspect": kinds >= THRESHOLDS["suspect_feature_count"],
        "unreadable": unreadable,
        "unreadable_count": len(unreadable),
        "density": density,
        "verdict": ("疑似 AI 腔：命中 %d 类特征（这是证据，不是结论）" % kinds
                    if kinds >= THRESHOLDS["suspect_feature_count"]
                    else "未达到“疑似”线（命中 %d 类）" % kinds),
    }
    if profile_mode:
        out["profile_mode"] = True
        out["profile_built_at"] = profile.get("built_at")
        out["profile_signature"] = profile.get("signature")
        if kinds >= THRESHOLDS["suspect_feature_count"]:
            out["verdict"] = ("超出本书作者基线：命中 %d 类超额特征"
                              "（这是证据，不是结论）" % kinds)
        else:
            out["verdict"] = "按本书作者基线：未超线（命中 %d 类）" % kinds
    return out


def scan_file(path):
    p = Path(path)
    if not p.exists():
        return {"ok": False, "error": "文件不存在：%s" % p}
    return dict(scan_text(p.read_text(encoding="utf-8", errors="ignore")),
                path=str(p))


def scan_book(root, chapter=None):
    """全书（或单章）扫句法层。零 token 只读，**不写盘、不改稿**。

    取正文的层按 `refined > checked > raw`（直接复用 `utils.cliche_scan.chapter_path`：
    同一个问题只许一份判据，别在这里再写一遍优先级）。
    章节集合取三层并集 —— 只看一层会在"只剩 refined"的工作区里零循环，报出假绿。
    """
    from utils.cliche_scan import chapter_path
    root = Path(root)
    if chapter:
        nums = [int(chapter)]
    else:
        found = set()
        for rel in ("data/chapters/refined", "data/chapters/checked", "data/chapters/raw"):
            d = root / rel
            if d.is_dir():
                found.update(int(f.stem) for f in d.glob("*.md") if f.stem.isdigit())
        nums = sorted(found)
    chapters = []
    for n in nums:
        p = chapter_path(n, root)
        if p is None:
            chapters.append({"chapter": n, "error": "这一章三层正文都没有"})
            continue
        text = p.read_text(encoding="utf-8", errors="replace")
        hits = scan_unreadable(text)
        # 分布型指标（R2，2026-11-16）：只报词表命中**不算体检**（OB37 回执 §四.1 第 1 条：
        # 那本书的词表体检报 0，而真正的病灶是四百处问答阶梯、一半对白不到 12 字）。
        # 这里把四个数并进同一份报告，界面上看到的"AI 腔体检"就必须带着它们。
        try:
            from utils import prose_metrics
            style = prose_metrics.analyze(text)
        except Exception as e:                             # noqa: BLE001
            style = {"error": "%s: %s" % (type(e).__name__, str(e)[:80])}
        chapters.append({
            "chapter": n,
            "file": str(p.relative_to(root)).replace("\\", "/"),
            "layer": p.parent.name,
            "chars": len(text),
            "hits": hits,
            "count": sum(h["count"] for h in hits),
            "style": style,
        })
    return {"ok": True, "chapters": chapters,
            "total": sum(c.get("count") or 0 for c in chapters),
            "style_note": "词表命中数与四个分布型数（连排对白/短对白比/段末短句比/说问密度）"
                          "在每章的 style 里 —— 只有词表命中不算体检。"}


def report_markdown(res):
    """给任务书/讨论用的一小段人话（没有命中就明说没有）。"""
    if not res.get("ok"):
        return "（扫描失败：%s）" % res.get("error")
    if not res.get("hits"):
        lines = ["机器扫了一遍，没有命中五类特征里任何一类 —— "
                 "但这不等于“没有 AI 腔”，作者的眼睛仍是第一位。"]
    else:
        lines = ["机器扫到 %d 类疑似特征（**证据，不是结论**）：" % res["feature_count"], ""]
        for h in res["hits"]:
            ex = "、".join("“%s”" % s for s in h["samples"][:3])
            lines.append("- **%s** ×%d：%s" % (h["label"], h["count"], ex))
            lines.append("  - 怎么改：%s" % h["hint"])
        lines += ["", "以上只说明“有这些形状”，是不是 AI 腔由你判断。"]
    unread = res.get("unreadable") or []
    if unread:
        # 句法层单独一段：它回答的是“这句读得通吗”，与上面“像不像 AI”不是一件事。
        lines += ["", "**另外，句法层扫到读不通的候选句**（不进上面的判定线，只看结构）：", ""]
        for h in unread:
            ex = "、".join("“%s”" % s for s in h["samples"][:3])
            lines.append("- %s ×%d：%s" % (h["label"], h["count"], ex))
            lines.append("  - 怎么改：%s" % h["hint"])
        lines += ["", "这一组只抓“结构缺件”（没头没尾、半句话）。语义上讲不通的句子"
                      "（要读懂上下文才知道缺什么）机器判不了，仍需你自己看。"]
    return "\n".join(lines)
