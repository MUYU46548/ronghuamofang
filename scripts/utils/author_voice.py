# -*- coding: utf-8 -*-
"""作者声纹画像（P1-1，2026-12-30）。

## 做什么

从**本书作者已确认文本**（`utils.provenance` 里的 作者原稿 / 作者改动 /
作者确认(锁定)）自动抽取声纹，落 `data/style/author_voice.json`：

- 句长 / 段长 / 对白占比 / 单句成段占比 / 段首主语重复率 / 对白标签率；
- 高频 3-gram、高频 6-gram（判断“同一模板复读”的基线）；
- 慎用词每千字、静态 AI 腔特征的每千字基线；
- 2–3 段原文凡例（few-shot，只学语感，不复制句子）；
- 正样本 = 作者当前句子；负样本 = 被替换/删掉的机器句（**不注入凡例**）。

## 怎么用

- `block(root)`：给 stage4 `writing_rules` 的注入块（不出现在发布树，只在本工作区）。
- `analyze_drift(root, text, chapter)`：生成后对比基线 → 逐维 `baseline/actual/rel/over`
  + `template_6grams` + `cautious_over` + `ai_voice` 基线报告；**只报告，不改写**。
- `nfctl author-voice [--build] [--check] [--chapter N] [--json]`：CLI 读口 / 重建 / 漂移。
- 改写后下次 `build_and_save` 会从 provenance 重新收正/负样本（自动回流）。

## 边界

零 token、确定性；不改正文、不调模型、不新增依赖。
没有作者已确认文本 → `active=false` + 原因，不编造画像、不冒充通过。
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from collections import Counter
from pathlib import Path

from utils.file_io import read_text, write_text
from utils import anchor_guard, provenance, style_analyzer
from utils.word_count import count_cn_words
from utils.ai_voice import WATCH_WORDS

VOICE_REL = Path("data") / "style" / "author_voice.json"
DRIFT_REL = Path("data") / "style" / "voice_drift.json"
AUTHOR_SOURCES = (provenance.SOURCE_AUTHOR_ORIGINAL,
                  provenance.SOURCE_AUTHOR_EDIT,
                  provenance.SOURCE_LOCKED)
MACHINE_SOURCES = (provenance.SOURCE_MOFANG, provenance.SOURCE_AI_REWRITE)
MIN_ACTIVE_CHARS = 50
DRIFT_THRESHOLD = 0.30
_TAG_RE = re.compile(r"”[^。！？\n]{0,12}(说|问|答|道|喊|叫|低声|开口|笑)")
_CJK_RE = re.compile(r"[^\u4e00-\u9fff]")


def voice_path(root="."):
    return Path(root) / VOICE_REL


def drift_path(root="."):
    return Path(root) / DRIFT_REL


def _cjk_only(text):
    return _CJK_RE.sub("", str(text or ""))


def _paragraphs(text):
    return [p.strip() for p in re.split(r"\n\s*\n", str(text or ""))
            if p.strip()]


def _chapter_nums(root):
    root = Path(root)
    nums = set()
    for layer in ("refined", "checked", "raw"):
        d = root / "data" / "chapters" / layer
        if d.is_dir():
            for p in d.glob("*.md"):
                if p.stem.isdigit():
                    nums.add(int(p.stem))
    return sorted(nums)


def _ngrams(text, n):
    cjk = _cjk_only(text)
    return Counter(cjk[i:i + n] for i in range(max(0, len(cjk) - n + 1)))


def _per_k(count, chars):
    return round(count / max(chars, 1) * 1000, 2)


def _measure(paragraphs, sentences):
    """对一组段落/句子算声纹指标（纯函数，author 与 drift 共用一把尺）。"""
    text = "\n\n".join(paragraphs or [])
    chars = count_cn_words(text)
    feats = style_analyzer.extract_style_features(text) or {}
    sent_lens = [count_cn_words(s) for s in (sentences or [])
                 if count_cn_words(s) > 0]
    para_lens = [count_cn_words(p) for p in (paragraphs or [])
                 if count_cn_words(p) > 0]
    avg_sent = feats.get("avg_sentence_len")
    if not avg_sent:
        avg_sent = round(sum(sent_lens) / len(sent_lens), 1) if sent_lens else 0
    avg_para = feats.get("avg_paragraph_len")
    if not avg_para:
        avg_para = round(sum(para_lens) / len(para_lens), 1) if para_lens else 0
    dialogue = feats.get("dialogue_ratio")
    if dialogue is None:
        qchars = sum(len(m) for m in re.findall(r"“([^”]*)”", text))
        dialogue = round(qchars / max(len(text), 1), 2)
    n_para = len(paragraphs or [])
    single = round(sum(1 for p in (paragraphs or [])
                       if len(provenance.split_sentences(p)) == 1)
                   / n_para, 2) if n_para else 0
    openings = [_cjk_only(p)[:2] for p in (paragraphs or [])
                if len(_cjk_only(p)) >= 2]
    repeats = sum(1 for i in range(1, len(openings))
                  if openings[i] == openings[i - 1])
    open_rate = round(repeats / max(len(openings) - 1, 1), 2) if len(openings) > 1 else 0
    top_openings = Counter(openings).most_common(5)
    quoted = [s for s in (sentences or []) if "“" in s and "”" in s]
    tagged = sum(1 for s in quoted if _TAG_RE.search(s))
    tag_rate = round(tagged / len(quoted), 2) if quoted else 0
    top3 = [{"gram": g, "count": c} for g, c in _ngrams(text, 3).most_common(20)
            if c >= 2]
    top6 = [{"gram": g, "count": c} for g, c in _ngrams(text, 6).most_common(15)
            if c >= 2]
    cautious = {w: _per_k(text.count(w), chars) for w in WATCH_WORDS}

    # 静态 ai_voice 特征的每千字基线（供 ai_voice.scan_text(profile=) 用）
    static_per_k = {}
    try:
        from utils import ai_voice as _av
        sc = _av.scan_text(text)
        for h in sc.get("hits") or []:
            static_per_k[h["code"]] = _per_k(int(h.get("count") or 0), chars)
        dens = sc.get("density") or {}
        if dens.get("applicable"):
            static_per_k["_colon_per_kchar"] = dens.get("colon_per_kchar", 0)
            static_per_k["_digits_per_300"] = dens.get("digits_per_300", 0)
    except Exception:                                          # noqa: BLE001
        pass

    metrics = {
        "chars": chars,
        "sentence_count": len(sentences or []),
        "paragraph_count": n_para,
        "avg_sentence_len": round(float(avg_sent or 0), 1),
        "avg_paragraph_len": round(float(avg_para or 0), 1),
        "dialogue_ratio": round(float(dialogue or 0), 3),
        "sentence_len_cv": round(float(feats.get("sentence_len_cv") or 0), 3),
        "single_sentence_para_ratio": single,
        "para_opening_repeat_rate": open_rate,
        "top_openings": [{"text": t, "count": c} for t, c in top_openings],
        "dialogue_tag_rate": tag_rate,
        "top_3grams": top3,
        "top_6grams": top6,
        "cautious_per_k": cautious,
        "static_features_per_k": static_per_k,
    }
    return metrics


def _collect_author(root):
    """收作者已确认句子/段落 + 被替换的机器句（负样本）。"""
    root = Path(root)
    led = provenance.load(root)
    if not led["ok"]:
        return {"ok": False, "error": led["error"],
                "sentences": [], "paragraphs": [], "chapters": [],
                "negative": []}
    author_sents, author_paras, chapters = [], [], []
    for n in _chapter_nums(root):
        text, layer = anchor_guard.chapter_text(root, n)
        if not str(text or "").strip():
            continue
        res = provenance.summarize(root, n, text=text, layer=layer)
        if not res.get("ok"):
            return {"ok": False, "error": res.get("error") or "provenance 读不出",
                    "sentences": [], "paragraphs": [], "chapters": [], "negative": []}
        auth = [r for r in (res.get("sentences") or [])
                if r.get("locked") or r.get("source") in AUTHOR_SOURCES]
        if not auth:
            continue
        chapters.append(n)
        keys = {r["hash"] for r in auth}
        author_sents.extend([r["text"] for r in auth if r.get("text")])
        for p in _paragraphs(text):
            ss = provenance.split_sentences(p)
            if any(provenance.sentence_key(s) in keys for s in ss):
                author_paras.append({"chapter": n, "text": p,
                                     "sentences": len(ss)})
    # 负样本：账本里机器来源、且不在当前正文中的句子；再补 raw 被替换的句子
    negative, seen = [], set()
    for n in _chapter_nums(root):
        text, _layer = anchor_guard.chapter_text(root, n)
        cur = {provenance.sentence_key(s)
               for s in provenance.split_sentences(text)}
        for h, e in (led["chapters"].get(str(n)) or {}).items():
            if e.get("source") in MACHINE_SOURCES and h not in cur:
                t = str(e.get("text") or "").strip()
                if 5 <= len(t) <= 200 and t not in seen:
                    seen.add(t)
                    negative.append(t)
        rp = root / "data" / "chapters" / "raw" / ("%02d.md" % n)
        if rp.is_file():
            try:
                raw = read_text(rp)
            except Exception:                                  # noqa: BLE001
                raw = ""
            for s in provenance.split_sentences(raw):
                k = provenance.sentence_key(s)
                if k not in cur and 5 <= len(s) <= 200 and s not in seen:
                    seen.add(s)
                    negative.append(s)
        if len(negative) >= 10:
            break
    # 改稿回执（P1-3）：作者删掉的句子也作为声纹负样本，形成学习回路
    try:
        from utils import rewrite_audit as _ra
        for s in _ra.negative_for_voice(root, limit=10):
            s = str(s or "").strip()
            if 5 <= len(s) <= 200 and s not in seen:
                seen.add(s)
                negative.append(s)
    except Exception:                                          # noqa: BLE001
        pass
    return {"ok": True, "sentences": author_sents, "paragraphs": author_paras,
            "chapters": chapters, "negative": negative[:10], "error": ""}


def _pick_fewshot(paragraphs, limit=3, max_chars=900):
    cand = [p for p in paragraphs if 20 <= len(p["text"]) <= 220]
    # 优先有对白、长度适中，保持原文顺序稳定
    cand.sort(key=lambda p: (-int("“" in p["text"]),
                             abs(len(p["text"]) - 120), p["chapter"]))
    picked, total = [], 0
    for p in cand:
        if len(picked) >= limit:
            break
        if total + len(p["text"]) > max_chars:
            continue
        picked.append(p)
        total += len(p["text"])
    return picked


def build_profile(root="."):
    """从当前工作区现算声纹（不写盘）。返回 profile dict。"""
    col = _collect_author(root)
    if not col.get("ok"):
        return {"version": 1, "active": False, "ok": False,
                "error": col.get("error") or "读不出作者文本", "reason": "",
                "metrics": {}, "fewshot": [], "positive_samples": [],
                "negative_samples": [], "chapters": []}
    sents = col["sentences"]
    paras = col["paragraphs"]
    text_len = count_cn_words("\n\n".join(p["text"] for p in paras))
    if not sents or not paras or text_len < MIN_ACTIVE_CHARS:
        return {"version": 1, "active": False, "ok": True,
                "reason": "作者已确认文本不足（作者改动/原稿/锁定句共 %d 汉字，需 ≥%d）"
                          "—— 不编造画像" % (text_len, MIN_ACTIVE_CHARS),
                "metrics": {}, "fewshot": [], "positive_samples": [],
                "negative_samples": [], "chapters": []}
    # 只用作者确认段落里的句子做句长/标签统计（避免把非作者段落混进基线）
    para_sents = []
    for p in paras:
        # 段落里只取作者来源的句子（段落可能混着机器句）
        for s in provenance.split_sentences(p["text"]):
            k = provenance.sentence_key(s)
            if any(k == provenance.sentence_key(x) for x in sents):
                para_sents.append(s)
    metrics = _measure([p["text"] for p in paras], para_sents or sents)
    fewshot = _pick_fewshot(paras)
    positives = [s.strip() for s in sents if 8 <= len(s.strip()) <= 200][:10]
    sig = hashlib.sha256("\n".join(sorted(sents)).encode("utf-8")).hexdigest()[:16]
    return {
        "version": 1, "active": True, "ok": True,
        "built_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "chapters": col["chapters"], "signature": sig,
        "metrics": metrics,
        "fewshot": [{"chapter": p["chapter"], "text": p["text"]} for p in fewshot],
        "positive_samples": positives,
        "negative_samples": col["negative"][:10],
        "notice": "只含作者已确认文本的统计与摘录；存本工作区 data/，不进 Git，不进发布树。",
    }


def build_and_save(root="."):
    prof = build_profile(root)
    if prof.get("active"):
        p = voice_path(root)
        p.parent.mkdir(parents=True, exist_ok=True)
        write_text(p, json.dumps(prof, ensure_ascii=False, indent=2) + "\n")
    return prof


def load(root="."):
    p = voice_path(root)
    res = {"version": 1, "active": False, "ok": True, "missing": not p.is_file(),
           "metrics": {}, "fewshot": [], "positive_samples": [],
           "negative_samples": [], "chapters": [], "error": ""}
    if not p.is_file():
        return res
    try:
        data = json.loads(read_text(p))
    except Exception as e:                                     # noqa: BLE001
        res.update({"ok": False, "error": "author_voice.json 读不出（%s: %s）"
                    % (type(e).__name__, str(e)[:120])})
        return res
    if not isinstance(data, dict):
        res.update({"ok": False, "error": "author_voice.json 顶层不是对象"})
        return res
    out = dict(res)
    out.update(data)
    out["missing"] = False
    return out


def block(root=".", build=True):
    """给 stage4 writing_rules 注入的作者声纹块；无作者文本/读不出返回 ""。"""
    prof = build_and_save(root) if build else load(root)
    if not prof.get("ok") or not prof.get("active"):
        return ""
    m = prof.get("metrics") or {}
    lines = ["## 作者声纹（从本书作者已确认文本自动统计；只学这个，不要抄句子）", ""]
    lines.append("- 句长：均 %.1f 汉字（长短交替 CV %.2f）；段长：均 %.1f 汉字"
                 % (float(m.get("avg_sentence_len") or 0),
                    float(m.get("sentence_len_cv") or 0),
                    float(m.get("avg_paragraph_len") or 0)))
    lines.append("- 对白占比 %.1f%%；单句成段占比 %.1f%%；段首主语重复率 %.1f%%；"
                 "对白标签率 %.1f%%"
                 % (float(m.get("dialogue_ratio") or 0) * 100,
                    float(m.get("single_sentence_para_ratio") or 0) * 100,
                    float(m.get("para_opening_repeat_rate") or 0) * 100,
                    float(m.get("dialogue_tag_rate") or 0) * 100))
    t3 = "、".join("%s×%d" % (x["gram"], x["count"])
                  for x in (m.get("top_3grams") or [])[:8])
    if t3:
        lines.append("- 作者高频三字（可保留，不要刻意重复造词）：" + t3)
    t6 = "、".join("%s×%d" % (x["gram"], x["count"])
                  for x in (m.get("top_6grams") or [])[:5])
    if t6:
        lines.append("- 作者自己就反复用的 6-gram（这些不算模板复读）：" + t6)
    caut = [(w, v) for w, v in (m.get("cautious_per_k") or {}).items() if v > 0]
    if caut:
        lines.append("- 作者慎用词基线（每千汉字）：" + "、".join(
            "%s %.1f" % (w, v) for w, v in sorted(caut, key=lambda x: -x[1])[:6]))
    few = prof.get("fewshot") or []
    if few:
        lines += ["", "### 原文凡例（作者本人确认过的段落；只学语感、节奏与称呼，不复制原句）"]
        for i, f in enumerate(few, 1):
            lines += ["", "凡例 %d（第 %s 章）" % (i, f.get("chapter")),
                      str(f.get("text") or "")]
    if prof.get("negative_samples"):
        lines += ["", "### 被作者换掉的机器句（负样本，只提醒别写成这样，不得当范文）"]
        for s in (prof.get("negative_samples") or [])[:3]:
            lines.append("- " + str(s)[:120])
    return "\n".join(lines).strip()


def _drift_dims(base, actual, threshold=DRIFT_THRESHOLD):
    keys = [("avg_sentence_len", "句长"), ("avg_paragraph_len", "段长"),
            ("dialogue_ratio", "对白占比"),
            ("single_sentence_para_ratio", "单句成段占比"),
            ("para_opening_repeat_rate", "段首主语重复率"),
            ("dialogue_tag_rate", "对白标签率")]
    out = []
    for k, label in keys:
        b, a = float(base.get(k) or 0), float(actual.get(k) or 0)
        if b:
            rel = (a - b) / b
            over = abs(rel) > threshold
        else:
            rel = 0.0 if not a else 1.0
            over = abs(a) > 0.10
        out.append({"key": k, "label": label, "baseline": round(b, 3),
                    "actual": round(a, 3), "rel": round(rel, 3), "over": bool(over)})
    return out


def analyze_drift(root=".", text="", chapter=None, profile=None):
    """生成文本 vs 作者声纹基线：只报告偏移与定位，不改写。"""
    prof = profile if profile is not None else load(root)
    if not prof.get("ok"):
        return {"ok": False, "active": False, "chapter": chapter,
                "error": prof.get("error") or "声纹读不出"}
    if not prof.get("active"):
        return {"ok": True, "active": False, "chapter": chapter,
                "reason": prof.get("reason") or "声纹未生效（没有作者已确认文本）",
                "drift": [], "over": [], "template_6grams": [],
                "cautious_over": []}
    paras = _paragraphs(text)
    sents = provenance.split_sentences(text)
    actual = _measure(paras, sents)
    base = prof.get("metrics") or {}
    dims = _drift_dims(base, actual)
    over = [d["key"] for d in dims if d["over"]]
    # 6-gram：模板复读 >3 次，且不是作者自己反复用的那几条
    allowed = {x["gram"] for x in (base.get("top_6grams") or [])}
    tmpl6 = [{"gram": g, "count": c}
             for g, c in _ngrams(text, 6).most_common(20)
             if c > 3 and g not in allowed][:8]
    # 慎用词超过作者基线（> 基线×2 且至少 +1/千字）
    cb = base.get("cautious_per_k") or {}
    ca = actual.get("cautious_per_k") or {}
    cautious_over = []
    for w in WATCH_WORDS:
        b, a = float(cb.get(w) or 0), float(ca.get(w) or 0)
        if a > 0 and a > max(b * 2, b + 1.0):
            cnt = text.count(w)
            sample = next((s for s in sents if w in s), "")
            cautious_over.append({"word": w, "baseline_per_k": b,
                                  "actual_per_k": a, "count": cnt,
                                  "sample": sample[:80]})
    ai = {"active": False}
    try:
        from utils import ai_voice as _av
        ai = _av.scan_text(text, profile=prof)
    except Exception as e:                                     # noqa: BLE001
        ai = {"active": False, "error": "%s: %s" % (type(e).__name__, str(e)[:120])}
    return {"ok": True, "active": True, "chapter": chapter,
            "metrics": actual, "drift": dims, "over": over,
            "threshold": DRIFT_THRESHOLD, "template_6grams": tmpl6,
            "cautious_over": cautious_over, "ai_voice": ai}


def report_book(root=".", chapters=None):
    """逐章漂移报告（只读 + 可写入 data/style/voice_drift.json）。"""
    prof = load(root)
    if not prof.get("ok") or not prof.get("active"):
        return {"ok": bool(prof.get("ok")), "active": False,
                "reason": prof.get("error") or prof.get("reason") or "声纹未生效",
                "chapters": []}
    rootp = Path(root)
    nums = ([int(x) for x in chapters] if chapters else _chapter_nums(rootp))
    out = []
    for n in nums:
        text, layer = anchor_guard.chapter_text(rootp, n)
        if not str(text or "").strip():
            continue
        r = analyze_drift(rootp, text, chapter=n, profile=prof)
        out.append({"chapter": n, "layer": layer,
                    "ok": r.get("ok"), "over": r.get("over") or [],
                    "drift": r.get("drift") or [],
                    "template_6grams": r.get("template_6grams") or [],
                    "cautious_over": r.get("cautious_over") or [],
                    "ai_voice_suspect": bool((r.get("ai_voice") or {}).get("suspect"))})
    rep = {"version": 1, "at": time.strftime("%Y-%m-%d %H:%M:%S"),
           "active": True, "built_at": prof.get("built_at"),
           "chapters": out,
           "over_count": sum(1 for x in out if x["over"] or x["template_6grams"]
                             or x["cautious_over"] or x["ai_voice_suspect"])}
    return rep


def write_drift_report(root=".", report=None):
    rep = report if report is not None else report_book(root)
    if not rep.get("active"):
        return None
    p = drift_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    write_text(p, json.dumps(rep, ensure_ascii=False, indent=2) + "\n")
    return p


def render(prof):
    if not prof.get("ok"):
        return "作者声纹：读不出 —— " + str(prof.get("error"))
    if not prof.get("active"):
        return "作者声纹：未生效 —— " + str(prof.get("reason") or "无作者已确认文本")
    m = prof.get("metrics") or {}
    lines = [
        "作者声纹（%s；来源章：%s）"
        % (prof.get("built_at") or "?", prof.get("chapters") or []),
        "句长 %.1f 汉字 · 段长 %.1f 汉字 · 对白 %.1f%% · 单句成段 %.1f%% · "
        "段首重复 %.1f%% · 对白标签率 %.1f%%"
        % (m.get("avg_sentence_len", 0), m.get("avg_paragraph_len", 0),
           float(m.get("dialogue_ratio") or 0) * 100,
           float(m.get("single_sentence_para_ratio") or 0) * 100,
           float(m.get("para_opening_repeat_rate") or 0) * 100,
           float(m.get("dialogue_tag_rate") or 0) * 100),
        "3-gram：" + "、".join("%s×%d" % (x["gram"], x["count"])
                               for x in (m.get("top_3grams") or [])[:8]),
        "正样本 %d 条 / 负样本 %d 条 / fewshot %d 段"
        % (len(prof.get("positive_samples") or []),
           len(prof.get("negative_samples") or []),
           len(prof.get("fewshot") or [])),
    ]
    return "\n".join(lines)
