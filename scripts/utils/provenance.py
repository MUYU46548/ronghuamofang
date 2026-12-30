# -*- coding: utf-8 -*-
"""逐句 provenance：正文每一句的来源标签（P0-3 第二刀，2026-12-30）。

## 要回答的问题（OB35 §5 P0-3）

“这句是作者原稿 / 作者改动 / 作者确认(锁定) / 墨坊生成 / AI 改写？”
第一刀（`utils/anchor_guard.py`）只做只读检查（回归锚 + 锁定原句是否还在），
不知道每句话是谁写的。本模块补上来源账：

- **来源账**：`data/canon/provenance.json`
  ```json
  {"version": 1, "updated_at": "...", "chapters": {
    "1": {"sentences": {"<sha256 句 key>": {"hash": "...", "text": "...",
                                             "source": "作者改动", "at": "..."}}}
  }}
  ```
  按**归一后的句子**做 key（标点走唯一实现 `utils/text_norm`，去空白、去尾标点），
  所以换行 / 标点形态变化不算“改了句”。占位记录只在**新句 / 改句**出现时写入；
  未记录的旧句按当前正文层推断（raw=墨坊生成，checked/refined=AI 改写）。
- **锁定句优先**：每次汇总都从第 N 章裁定卡现算 `locked_quotes`（`fact_ledger.load_card`
  + `inherit` 同一把尺），命中即标“作者确认(锁定)”—— 不靠账本记，卡片一改就跟着变。
- **写入挂钩**（只在作者动作 / 采用候选后调用；不自动改正文）：
  - 作者手改落盘（`POST /chapters/save`）→ 新/改句标“作者改动”，没动过的旧句保持原标签；
  - 作者采用段落候选（`POST /chapters/paragraph/apply`）→ 新句标“AI 改写”；
  - 外部导入（后续刀）可调用 `record_new_sentences(..., source="作者原稿")`。
- **读口**：`GET /canon/provenance?chapter=N`（只读，Agent 也可读）与
  `python scripts/nfctl.py provenance [--chapter N] [--json]`。

## 边界

- 只读正文，不替换、不改写、不调模型、不新增依赖。
- 读不到（文件坏 JSON / 找不到正文）→ 显式报错，**不冒充“全部未记录/通过”**（S-09）。
- 账本备份落 `data/canon/history/`（与事实台账同一个目录，留最近 10 份）。
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import time
from pathlib import Path

from utils.file_io import read_text, write_text
from utils.text_norm import normalize_chinese_punctuation

PROVENANCE_REL = Path("data") / "canon" / "provenance.json"
HISTORY_REL = Path("data") / "canon" / "history"
MAX_HISTORY = 10
CHAPTER_LAYERS = ("refined", "checked", "raw")

SOURCE_AUTHOR_ORIGINAL = "作者原稿"
SOURCE_AUTHOR_EDIT = "作者改动"
SOURCE_LOCKED = "作者确认(锁定)"
SOURCE_MOFANG = "墨坊生成"
SOURCE_AI_REWRITE = "AI 改写"
SOURCE_UNKNOWN = "未记录"
ALL_SOURCES = (SOURCE_AUTHOR_ORIGINAL, SOURCE_AUTHOR_EDIT, SOURCE_LOCKED,
               SOURCE_MOFANG, SOURCE_AI_REWRITE, SOURCE_UNKNOWN)
_STORABLE_SOURCES = (SOURCE_AUTHOR_ORIGINAL, SOURCE_AUTHOR_EDIT,
                     SOURCE_MOFANG, SOURCE_AI_REWRITE)

_PUNCT = "。！？!?…，,；;：:\"“”'‘’（）()【】[]《》〈〉—…"
_SENT_RE = re.compile(
    r"[^。！？!?…\n]+[。！？!?…]+[\u201d\u2019\u300d\u300f\"']?"
    r"|[^。！？!?…\n]+$")
_CHAPTER_TITLE_RE = re.compile(
    r"^第\s*[0-9一二三四五六七八九十百千零两]+\s*[章回节](?:\s*\S.{0,40})?$")


def path(root="."):
    return Path(root) / PROVENANCE_REL


def _now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _norm(text):
    s = str(text if text is not None else "")
    try:
        s = normalize_chinese_punctuation(s)
    except Exception:                                          # noqa: BLE001
        pass
    return re.sub(r"\s+", "", s)


def sentence_key(text):
    """句 key：归一 + 去尾标点后 sha256（同一句话换标点/换行不算改）。"""
    core = _norm(text).strip(_PUNCT)
    return hashlib.sha256(core.encode("utf-8")).hexdigest() if core else ""


def split_sentences(text):
    """把章节正文拆成句子（跳过 markdown 标题行与空行）。"""
    out = []
    for line in str(text or "").splitlines():
        line = line.strip()
        if not line or re.match(r"^#{1,6}\s", line):
            continue
        if _CHAPTER_TITLE_RE.match(line):
            continue
        for part in _SENT_RE.findall(line):
            part = part.strip()
            if part and sentence_key(part):
                out.append(part)
    return out


def default_for_layer(layer):
    """未记录句子的推断来源（按当前正文层；raw=墨坊生成，checked/refined=AI 改写）。"""
    if layer == "raw":
        return SOURCE_MOFANG
    if layer in ("checked", "refined"):
        return SOURCE_AI_REWRITE
    return SOURCE_UNKNOWN


# ---------------------------------------------------------------- 账本读写
def load(root="."):
    """读来源账。返回 `{exists, ok, chapters: {章: {key: entry}}, error}`（不抛）。"""
    p = path(root)
    res = {"exists": p.is_file(), "ok": True, "chapters": {}, "error": ""}
    if not p.is_file():
        return res
    try:
        data = json.loads(read_text(p))
    except Exception as e:                                     # noqa: BLE001
        res.update({"ok": False,
                    "error": "provenance.json 读不出（%s: %s）"
                             % (type(e).__name__, str(e)[:120])})
        return res
    if not isinstance(data, dict) or not isinstance(data.get("chapters"), dict):
        res.update({"ok": False, "error": "provenance.json 顶层不是 {chapters: {...}}"})
        return res
    chapters = {}
    for ch, val in data["chapters"].items():
        if not isinstance(val, dict):
            res.update({"ok": False, "error": "provenance.json 第 %s 章不是对象" % ch})
            return res
        sents = val.get("sentences")
        if isinstance(sents, list):
            fixed = {}
            for it in sents:
                if isinstance(it, dict) and it.get("hash"):
                    fixed[str(it["hash"])] = it
                else:
                    res.update({"ok": False,
                                "error": "provenance.json 第 %s 章 sentences 条目坏了" % ch})
                    return res
            sents = fixed
        if not isinstance(sents, dict):
            res.update({"ok": False,
                        "error": "provenance.json 第 %s 章 sentences 不是对象/列表" % ch})
            return res
        chapters[str(ch)] = sents
    res["chapters"] = chapters
    return res


def _backup(root, p):
    p = Path(p)
    if not p.is_file():
        return
    d = Path(root) / HISTORY_REL
    d.mkdir(parents=True, exist_ok=True)
    dest = d / ("%s_%s%s" % (p.stem, time.strftime("%Y%m%d_%H%M%S"), p.suffix))
    n = 1
    while dest.exists():
        dest = d / ("%s_%s_%d%s"
                    % (p.stem, time.strftime("%Y%m%d_%H%M%S"), n, p.suffix))
        n += 1
    shutil.copy2(p, dest)
    mine = sorted(d.glob("%s_*%s" % (p.stem, p.suffix)))
    for old in mine[:-MAX_HISTORY]:
        try:
            old.unlink()
        except OSError:
            pass


def _save(root, chapters):
    p = path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    _backup(root, p)
    data = {"version": 1, "updated_at": _now(),
            "chapters": {k: {"sentences": v} for k, v in sorted(chapters.items())}}
    write_text(p, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    return p


# ---------------------------------------------------------------- 记录来源
def record_change(root, chapter, old_text, new_text, source, old_default=""):
    """写盘前后调一次：新句/改句打 `source`；旧句若没有账且给了 old_default 就补上。

    返回 `(ok, info)`；账本坏 JSON 时 **不覆盖**，返回 `(False, 错误)` 让调用方说读不出。
    """
    if source not in _STORABLE_SOURCES:
        return False, "来源标签不认识：%r（只认 %s）" % (
            source, " / ".join(_STORABLE_SOURCES))
    if old_default and old_default not in _STORABLE_SOURCES:
        return False, "旧句默认标签不认识：%r" % (old_default,)
    led = load(root)
    if not led["ok"]:
        return False, led["error"] or "provenance.json 读不出"
    key = str(int(chapter))
    chapters = {k: dict(v) for k, v in led["chapters"].items()}
    entries = dict(chapters.get(key) or {})
    old_keys = set()
    for s in split_sentences(old_text):
        k = sentence_key(s)
        old_keys.add(k)
        if old_default and k not in entries:
            entries[k] = {"hash": k, "text": s, "source": old_default, "at": _now()}
    new_count = 0
    for s in split_sentences(new_text):
        k = sentence_key(s)
        if k not in old_keys:
            if k not in entries:
                entries[k] = {"hash": k, "text": s, "source": source, "at": _now()}
                new_count += 1
        elif k not in entries and old_default:
            entries[k] = {"hash": k, "text": s, "source": old_default, "at": _now()}
    if new_count == 0 and not entries:
        return True, {"chapter": int(chapter), "new": 0, "marked": 0}
    chapters[key] = entries
    _save(root, chapters)
    return True, {"chapter": int(chapter), "new": new_count,
                  "marked": len(entries), "source": source}


def record_new_sentences(root, chapter, text, source):
    """没有旧稿可比时（如只拿到新正文）只给未入账的句子打标签。"""
    return record_change(root, chapter, "", text, source, old_default="")


def snapshot_chapter_layers(root, chapter):
    """记一下三层正文（raw/checked/refined）当前内容，供写盘后比对改动。"""
    out = {}
    for layer in CHAPTER_LAYERS:
        p = (Path(root) / "data" / "chapters" / layer
             / ("%02d.md" % int(chapter)))
        if p.is_file():
            out[layer] = read_text(p)
    return out


def record_layer_changes(root, chapter, before, source):
    """写盘前后用：`before` 是 `snapshot_chapter_layers()` 的结果；改了哪一层就给新句打标签。"""
    changed, errors = [], []
    for layer in CHAPTER_LAYERS:
        p = (Path(root) / "data" / "chapters" / layer
             / ("%02d.md" % int(chapter)))
        new = read_text(p) if p.is_file() else ""
        old = (before or {}).get(layer, "")
        if new == old:
            continue
        ok, info = record_change(root, chapter, old, new, source,
                                 old_default=default_for_layer(layer) if old else "")
        if not ok:
            errors.append("%s: %s" % (layer, info))
            continue
        changed.append({"layer": layer, "new": (info.get("new", 0)
                                                if isinstance(info, dict) else 0)})
    if errors:
        return False, "；".join(errors)
    return True, {"chapter": int(chapter), "changed": changed, "source": source}


# ---------------------------------------------------------------- 读口
def _locked_quotes(root, chapter):
    try:
        from utils import fact_ledger, anchor_guard
        card = fact_ledger.load_card(root, chapter)
        if card.get("ok") and card.get("card"):
            quotes, _bad = anchor_guard._quote_list((card.get("card") or {}).get("locked_quotes"))
            return quotes
    except Exception:                                          # noqa: BLE001
        pass
    return []


def summarize(root=".", chapter=1, text=None, layer=""):
    """第 N 章逐句来源汇总。读不到 -> `ok=False` + `error`（不冒充全部未记录）。"""
    ch = int(chapter)
    led = load(root)
    if not led["ok"]:
        return {"ok": False, "active": True, "error": led["error"],
                "chapter": ch, "layer": layer, "sentences": [], "counts": {}}
    if text is None:
        from utils import anchor_guard
        text, layer = anchor_guard.chapter_text(root, ch)
    if not str(text or "").strip():
        return {"ok": False, "active": led["exists"],
                "error": "第%d章找不到正文（data/chapters/{refined,checked,raw}/%02d.md 都没有）"
                         "—— 不是空来源，也当不上通过" % (ch, ch),
                "chapter": ch, "layer": layer, "sentences": [], "counts": {}}
    locked_quotes = _locked_quotes(root, ch)
    locked_norms = [_norm(q) for q in locked_quotes if _norm(q)]
    entries = led["chapters"].get(str(ch), {})
    rows, counts = [], {}
    for i, s in enumerate(split_sentences(text)):
        k = sentence_key(s)
        n = _norm(s)
        locked = any(q and (q in n or n in q) for q in locked_norms)
        if locked:
            src = SOURCE_LOCKED
        elif k in entries:
            src = entries[k].get("source") or SOURCE_UNKNOWN
        else:
            src = default_for_layer(layer)
        counts[src] = counts.get(src, 0) + 1
        rows.append({"index": i, "hash": k, "text": s, "source": src,
                     "locked": locked, "recorded": (k in entries) or locked})
    return {"ok": True, "active": bool(led["exists"] or locked_quotes),
            "ledger_exists": led["exists"], "chapter": ch, "layer": layer,
            "sentences": rows, "counts": counts, "error": ""}


def _chapter_numbers(root):
    nums = set()
    for layer in CHAPTER_LAYERS:
        d = Path(root) / "data" / "chapters" / layer
        if d.is_dir():
            for p in d.glob("*.md"):
                if p.stem.isdigit():
                    nums.add(int(p.stem))
    led = load(root)
    if led["ok"]:
        for ch in led["chapters"]:
            if str(ch).isdigit():
                nums.add(int(ch))
    return sorted(nums)


def summarize_book(root="."):
    """全书逐章汇总（CLI 无 --chapter 时用）。"""
    parts = []
    for n in _chapter_numbers(root):
        parts.append(summarize(root, n))
    counts = {}
    for p in parts:
        for k, v in (p.get("counts") or {}).items():
            counts[k] = counts.get(k, 0) + v
    errors = [p.get("error") for p in parts if not p.get("ok") and p.get("error")]
    return {"ok": not errors, "chapters": parts, "counts": counts,
            "error": "；".join(errors[:3])}


def render(result):
    """CLI 友好文本。"""
    if not result.get("ok") and not result.get("chapters"):
        return "逐句来源：读不出 —— " + str(result.get("error") or "未知原因")
    parts = result.get("chapters") if "chapters" in result else [result]
    lines = []
    for p in parts:
        if not p.get("ok"):
            lines.append("第%s章：读不出 —— %s" % (p.get("chapter"), p.get("error")))
            continue
        lines.append("第%s章（%s 层）：%d 句" % (
            p.get("chapter"), p.get("layer") or "?", len(p.get("sentences") or [])))
        for row in p.get("sentences") or []:
            lines.append("  [%d][%s] %s" % (
                row.get("index", 0), row.get("source", SOURCE_UNKNOWN),
                row.get("text", "")))
        counts = p.get("counts") or {}
        if counts:
            lines.append("  小计：" + " · ".join(
                "%s %d" % (k, v) for k, v in sorted(counts.items())))
    return "\n".join(lines)
