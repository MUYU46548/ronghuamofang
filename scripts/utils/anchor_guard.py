# -*- coding: utf-8 -*-
"""回归锚 + 作者原句锁定（P0-3 第一刀，2026-12-30）。

## 要治的病（来自 OB35 人工改稿账，`docs/OB35-人工改稿前后分析-20261229.md:383-392`）

- **已修项回归**：12-19 一轮“黑名单修正”两分钟后被下一状态几乎逐字改回（相似度 0.9998）；
  12-09 删掉的“刺地开缝”12-11 第三章重写又带回来。没人每轮自动 grep “已修项还在不在”。
- **作者原句被误改**：“踩镲”“仿佛细胞在哭泣”“室内蔬菜”“这里不是圣卫军的营地”“裙袖飘飘”
  被当 AI 味/残句改掉又恢复 —— 合一有 `locked_quotes` 字段，但没有任何东西检查它。

## 两个数据来源（都在工作区自己盘上，不读方寸）

### 1. `data/canon/anchors.json`（回归锚清单，作者/AI 手写）

```json
{
  "version": 1,
  "anchors": [
    {"id": "A1", "text": "后颈的监控术式", "kind": "must_not_exist",
     "scope": "book", "note": "统一前颈"},
    {"id": "A2", "text": "2026年5月", "kind": "must_exist",
     "scope": "chapter", "chapter": 2, "note": "第二章时间锚"}
  ]
}
```

- `anchors[]` 每条：`text`（锚串）/ `kind`（`must_exist` 必须出现 | `must_not_exist` 不许出现）/
  `scope`（`book` 全书 | `chapter` 指定章；给 `chapter` 不给 `scope` 自动按 chapter）/
  `chapter`（chapter 作用域必填）/ 可选 `id`、`note`。
- 也认顶层 `"must_exist": ["…"]` / `"must_not_exist": ["…"]` 的字符串或对象列表（缺省 book 作用域、kind 取所在键）。
- 中文别名：`必须出现/必须存在/应有` → must_exist；`不许出现/不得出现/禁止出现/绝不出现` → must_not_exist。
- 坏 JSON / 坏条目（缺 text、kind 不认识、chapter 作用域缺正整数章号）→ **issue，不当作通过**（S-09：读不到就说读不到）。

### 2. `data/canon/cards/NN.json` 的 `locked_quotes`（作者原句锁定，裁定卡已有字段）

- 复用 `fact_ledger.load_card`：`inherit: true` 时按既有规矩继承上一章的可继承字段
  （**时间锚不继承** 的规矩不动，这本模块不碰时间锚）。
- 每条锁定原句在本章正文（最接近成品那一层）里找不到 → `locked_quote_missing`。

## 文本口径（S-09）

- 标点归一：唯一实现 `utils.text_norm.normalize_chinese_punctuation`（两边都归一再比）；
- 空白：两边都去掉空白再比（排版换行不算改动）；
- 章正文层次：`refined` > `checked` > `raw`，逐章取最接近成品那一层（与 stage7 `merge_book` 同序）。

## 未启用（不误伤旧工作区）

`anchors.json` 不存在 **且** 没有任何裁定卡带 `locked_quotes` → `active=False, ok=True`。
调用方必须照 `summary()` 的话说“未生效（不是通过）”，不许当通过。

## 只读检查 + 一个录入写口

检查路径不改任何正文、不写任何文件、不调模型、不新增依赖。`save_anchors()` 是界面录入
的写口（只在 `POST /canon/anchors` GUI 双因子 + 禁名单后调用），只写
`data/canon/anchors.json`（覆盖前备份到 `data/canon/history/`）。

判据见 `tests/unit/test_anchor_guard.py`。
"""
from __future__ import annotations

import json
import re
import shutil
import time
from pathlib import Path

from utils.file_io import read_text
from utils import fact_ledger

ANCHORS_REL = Path("data") / "canon" / "anchors.json"
HISTORY_REL = Path("data") / "canon" / "history"
MAX_HISTORY = 10
CHAPTER_LAYERS = ("refined", "checked", "raw")

KIND_MUST_EXIST = "must_exist"
KIND_MUST_NOT_EXIST = "must_not_exist"
_KIND_ALIASES = {
    "must_exist": KIND_MUST_EXIST,
    "必须出现": KIND_MUST_EXIST,
    "必须存在": KIND_MUST_EXIST,
    "应有": KIND_MUST_EXIST,
    "must_not_exist": KIND_MUST_NOT_EXIST,
    "不许出现": KIND_MUST_NOT_EXIST,
    "不得出现": KIND_MUST_NOT_EXIST,
    "禁止出现": KIND_MUST_NOT_EXIST,
    "绝不出现": KIND_MUST_NOT_EXIST,
    "必须不存在": KIND_MUST_NOT_EXIST,
}
_SCOPE_ALIASES = {
    "book": "book", "整书": "book", "整本书": "book", "全书": "book",
    "chapter": "chapter", "章": "chapter", "本章": "chapter", "章节": "chapter",
    "指定章": "chapter", "指定章节": "chapter",
}


# ---------------------------------------------------------------- 基础
def anchors_path(root="."):
    return Path(root) / ANCHORS_REL


def _norm(text):
    """比较用归一：标点走唯一实现 text_norm（S-09），再去掉空白。"""
    s = str(text if text is not None else "")
    try:
        from utils.text_norm import normalize_chinese_punctuation
        s = normalize_chinese_punctuation(s)
    except Exception:                                          # noqa: BLE001
        pass
    return re.sub(r"\s+", "", s)


def chapter_text(root, chapter):
    """这一章最接近成品的正文 + 层名（refined > checked > raw）。没有返回 ("", "")。"""
    for layer in CHAPTER_LAYERS:
        p = Path(root) / "data" / "chapters" / layer / ("%02d.md" % int(chapter))
        if p.is_file():
            return read_text(p), layer
    return "", ""


def _card_files(root):
    d = fact_ledger.cards_dir(root)
    if not d.is_dir():
        return []
    return [p for p in sorted(d.glob("*.json")) if p.stem.isdigit()]


def _has_locked_quotes(root):
    for p in _card_files(root):
        try:
            data = json.loads(read_text(p))
        except Exception:                                      # noqa: BLE001
            # 坏卡读不出：它可能是带 locked_quotes 的卡。不能把“读不出”当“未启用”。
            return True
        if isinstance(data, dict) and data.get("locked_quotes"):
            return True
    return False


def normalize_anchors(raw):
    """把界面提交的锚条目规整为 `anchors[]`；返回 `(items, errors)`（不写盘）。"""
    if isinstance(raw, dict):
        raw = raw.get("anchors")
    if not isinstance(raw, list):
        return [], ["anchors 必须是列表"]
    items, errors, seen = [], [], set()
    for i, it in enumerate(raw):
        where = "anchors[%d]" % i
        if not isinstance(it, dict):
            errors.append("%s 不是对象" % where)
            continue
        text = str(it.get("text") or it.get("quote") or "").strip()
        if not text:
            errors.append("%s 缺 text（要守的原句不能空）" % where)
            continue
        kind_raw = str(it.get("kind") or it.get("type") or "").strip()
        kind = _KIND_ALIASES.get(kind_raw) or _KIND_ALIASES.get(kind_raw.lower())
        if not kind:
            errors.append("%s kind 不认识：%r（只认 must_exist / must_not_exist）"
                          % (where, kind_raw))
            continue
        scope_raw = str(it.get("scope") or "").strip()
        chapter_raw = it.get("chapter")
        if scope_raw:
            scope = _SCOPE_ALIASES.get(scope_raw) or _SCOPE_ALIASES.get(scope_raw.lower())
            if not scope:
                errors.append("%s scope 不认识：%r（只认 book / chapter）"
                              % (where, scope_raw))
                continue
        else:
            scope = "chapter" if chapter_raw not in (None, "") else "book"
        chapter = None
        if scope == "chapter":
            try:
                chapter = int(chapter_raw)
                if chapter < 1:
                    raise ValueError
            except (TypeError, ValueError):
                errors.append("%s scope=chapter 需要正整数 chapter（得到 %r）"
                              % (where, chapter_raw))
                continue
        aid = str(it.get("id") or "").strip()
        if not aid or aid in seen:
            n = 1
            while ("A%d" % n) in seen:
                n += 1
            aid = "A%d" % n
        seen.add(aid)
        items.append({"id": aid, "text": text, "kind": kind, "scope": scope,
                      "chapter": chapter,
                      "note": str(it.get("note") or "").strip()})
    return items, errors


def _backup_anchors(root, p):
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


def save_anchors(root, anchors):
    """界面录入写口：校验 → 备份旧 anchors.json → 写新清单。返回 `(ok, msg, items)`。"""
    items, errors = normalize_anchors(anchors)
    if errors:
        return False, "回归锚里有坏条目：" + "；".join(errors[:5]), []
    p = anchors_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    _backup_anchors(root, p)
    data = {"version": 1, "anchors": items}
    from utils.file_io import write_text
    write_text(p, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    return True, "已保存 %d 条回归锚（旧版已备份）" % len(items), items


def active(root="."):
    """是否启用了本闸：anchors.json 存在，或任一裁定卡带 locked_quotes。"""
    return anchors_path(root).is_file() or _has_locked_quotes(root)


# ---------------------------------------------------------------- 读数据
def load_anchors(root="."):
    """读 `data/canon/anchors.json`。返回 `{exists, ok, anchors, warnings, error}`。

    **不抛异常**：解析失败/坏条目 -> `ok=False` + `error`（调用方必须当 issue，不许静默放行）。
    """
    p = anchors_path(root)
    res = {"exists": False, "ok": True, "anchors": [], "warnings": [], "error": ""}
    if not p.is_file():
        return res
    res["exists"] = True
    try:
        data = json.loads(read_text(p))
    except Exception as e:                                     # noqa: BLE001
        res.update({"ok": False,
                    "error": "anchors.json 读不出（%s: %s）" % (type(e).__name__, str(e)[:120])})
        return res
    if not isinstance(data, dict):
        res.update({"ok": False, "error": "anchors.json 顶层不是对象"})
        return res

    raw_items = []
    raw = data.get("anchors")
    if raw is not None:
        if not isinstance(raw, list):
            res.update({"ok": False, "error": "`anchors` 不是列表"})
            return res
        for i, it in enumerate(raw):
            raw_items.append((it, "", "anchors[%d]" % i))
    for key, kind in (("must_exist", KIND_MUST_EXIST),
                      ("must_not_exist", KIND_MUST_NOT_EXIST)):
        lst = data.get(key)
        if lst is None:
            continue
        if not isinstance(lst, list):
            res.update({"ok": False, "error": "`%s` 不是列表" % key})
            return res
        for i, it in enumerate(lst):
            raw_items.append((it, kind, "%s[%d]" % (key, i)))

    anchors, warnings, bad = [], list(res.get("warnings") or []), []
    seen_ids = set()
    for raw_it, default_kind, where in raw_items:
        if isinstance(raw_it, str):
            text = raw_it.strip()
            kind_raw = default_kind
            scope_raw = ""
            chapter_raw = None
            note = ""
            aid_raw = ""
            if not kind_raw:
                bad.append("%s 是字符串但不在 `must_exist` / `must_not_exist` 里（缺 kind）" % where)
                continue
        elif isinstance(raw_it, dict):
            text = str(raw_it.get("text") or raw_it.get("quote") or "").strip()
            kind_raw = str(raw_it.get("kind") or raw_it.get("type") or default_kind or "").strip()
            scope_raw = str(raw_it.get("scope") or "").strip()
            chapter_raw = raw_it.get("chapter")
            note = str(raw_it.get("note") or "").strip()
            aid_raw = str(raw_it.get("id") or "").strip()
        else:
            bad.append("%s 不是对象/字符串" % where)
            continue
        if not text:
            bad.append("%s 缺 text" % where)
            continue
        kind = _KIND_ALIASES.get(kind_raw) or _KIND_ALIASES.get(kind_raw.lower())
        if not kind:
            bad.append("%s kind 不认识：%r（只认 must_exist / must_not_exist）" % (where, kind_raw))
            continue
        if scope_raw:
            scope = _SCOPE_ALIASES.get(scope_raw) or _SCOPE_ALIASES.get(scope_raw.lower())
            if not scope:
                bad.append("%s scope 不认识：%r（只认 book / chapter）" % (where, scope_raw))
                continue
        else:
            scope = "chapter" if chapter_raw not in (None, "") else "book"
        chapter = None
        if scope == "chapter":
            try:
                chapter = int(chapter_raw)
                if chapter < 1:
                    raise ValueError
            except (TypeError, ValueError):
                bad.append("%s scope=chapter 需要正整数 chapter（得到 %r）" % (where, chapter_raw))
                continue
        elif chapter_raw not in (None, ""):
            warnings.append("%s scope=book，给了 chapter=%r 已忽略" % (where, chapter_raw))
        aid = aid_raw or ("A%d" % (len(anchors) + 1))
        if aid in seen_ids:
            warnings.append("%s id=%s 重复，改用序号" % (where, aid))
            aid = "A%d" % (len(anchors) + 1)
        seen_ids.add(aid)
        anchors.append({"id": aid, "text": text, "kind": kind, "scope": scope,
                        "chapter": chapter, "note": note, "where": where})

    res["warnings"] = warnings
    res["anchors"] = anchors
    if bad:
        res["ok"] = False
        res["error"] = "anchors 里有坏条目：" + "；".join(bad[:5])
    return res


def _quote_list(raw):
    """`locked_quotes` 规整成 [str]。返回 `(quotes, bad)`。"""
    if raw in (None, ""):
        return [], ""
    if isinstance(raw, str):
        items = [raw]
    elif isinstance(raw, list):
        items = raw
    else:
        return [], "locked_quotes 不是列表/字符串"
    out, seen = [], set()
    for i, it in enumerate(items):
        if isinstance(it, str):
            t = it.strip()
        elif isinstance(it, dict):
            t = str(it.get("text") or it.get("quote") or "").strip()
        else:
            return [], "locked_quotes[%d] 不是字符串/对象" % i
        if not t:
            return [], "locked_quotes[%d] 为空" % i
        key = _norm(t)
        if key in seen:
            continue
        seen.add(key)
        out.append(t)
    return out, ""


# ---------------------------------------------------------------- 检查
def _chapter_issues(anchors, chapter, ntext, card):
    """单章的 issue（锁定原句缺失 + 适用本章的锚）。`ntext` 已是归一后文本。"""
    issues = []
    if isinstance(card, dict):
        quotes, bad = _quote_list(card.get("locked_quotes"))
        if bad:
            issues.append({"code": "bad_locked_quotes", "chapter": chapter,
                           "detail": "第%d章裁定卡 %s" % (chapter, bad)})
        for q in quotes:
            if _norm(q) not in ntext:
                issues.append({
                    "code": "locked_quote_missing", "chapter": chapter, "text": q,
                    "detail": "第%d章 作者原句锁定缺失：“%s”在正文里找不到"
                              "（改锁定句要作者点头，不改就放回原句）" % (chapter, q),
                })
    for a in anchors:
        if a["scope"] == "chapter":
            if a["chapter"] != chapter:
                continue
        elif a["kind"] == KIND_MUST_EXIST:
            # 书级 must_exist 要全书画一起看，由 check_book 汇总判，这里不判
            continue
        found = _norm(a["text"]) in ntext
        note = ("（%s）" % a["note"]) if a.get("note") else ""
        if a["kind"] == KIND_MUST_NOT_EXIST and found:
            issues.append({
                "code": "anchor_regressed", "anchor_id": a["id"],
                "chapter": chapter, "text": a["text"],
                "detail": "回归锚复现：第%d章 又出现“%s”%s" % (chapter, a["text"], note),
            })
        elif a["kind"] == KIND_MUST_EXIST and not found:
            issues.append({
                "code": "anchor_missing", "anchor_id": a["id"],
                "chapter": chapter, "text": a["text"],
                "detail": "回归锚丢失：第%d章 找不到“%s”%s" % (chapter, a["text"], note),
            })
    return issues


def check_chapter(root=".", chapter=None, text=None):
    """查一章：作者原句锁定 + 本章适用的回归锚。

    `text` 给了就按它查（调用方已有正文时用，省一次读盘）；没给就读
    `data/chapters/{refined,checked,raw}/NN.md`。未启用 -> `active=False, ok=True`（不是通过）。
    """
    rootp = Path(root)
    act = active(rootp)
    res = {"active": act, "ok": True, "chapter": chapter, "issues": [],
           "warnings": [], "layer": ""}
    if not act:
        return res
    issues, warnings = [], []
    loaded = load_anchors(rootp)
    warnings.extend(loaded.get("warnings") or [])
    if not loaded.get("ok"):
        issues.append({"code": "bad_anchors", "chapter": chapter,
                       "detail": loaded.get("error") or "anchors.json 读不出"})
        anchors = []
    else:
        anchors = loaded.get("anchors") or []

    ch = int(chapter)
    if text is None:
        try:
            text, layer = chapter_text(rootp, ch)
        except Exception as e:                                 # noqa: BLE001
            text, layer = "", ""
            issues.append({"code": "chapter_unreadable", "chapter": ch,
                           "detail": "第%d章正文读不出（%s: %s）" % (ch, type(e).__name__, str(e)[:120])})
        res["layer"] = layer
        if not str(text or "").strip():
            issues.append({
                "code": "no_chapter_text", "chapter": ch,
                "detail": "第%d章找不到正文（data/chapters/{refined,checked,raw}/%02d.md 都没有）"
                          "—— 未核，不当作通过" % (ch, ch),
            })
            res.update({"ok": False, "issues": issues, "warnings": warnings})
            return res

    card_res = fact_ledger.load_card(rootp, ch)
    warnings.extend(card_res.get("warnings") or [])
    card = None
    if card_res.get("exists") and not card_res.get("ok"):
        issues.append({"code": "bad_chapter_card", "chapter": ch,
                       "detail": "第%d章裁定卡读不出：%s"
                                 % (ch, card_res.get("error") or "未知错误")})
    elif card_res.get("ok"):
        card = card_res.get("card")

    issues.extend(_chapter_issues(anchors, ch, _norm(text), card))
    res.update({"ok": not issues, "issues": issues, "warnings": warnings})
    return res


def check_book(root="."):
    """查全书：各章锁定原句/章锚/书级 must_not_exist + 书级 must_exist 汇总。

    未启用 -> `active=False, ok=True`（调用方要说“未生效（不是通过）”）。
    """
    rootp = Path(root)
    act = active(rootp)
    res = {"active": act, "ok": True, "issues": [], "warnings": [],
           "chapters": [], "anchors": 0, "locked_quotes": 0}
    if not act:
        return res
    issues, warnings = [], []
    loaded = load_anchors(rootp)
    warnings.extend(loaded.get("warnings") or [])
    if not loaded.get("ok"):
        issues.append({"code": "bad_anchors", "detail": loaded.get("error") or "anchors.json 读不出"})
        anchors = []
    else:
        anchors = loaded.get("anchors") or []

    nums = set()
    for layer in CHAPTER_LAYERS:
        d = rootp / "data" / "chapters" / layer
        if d.is_dir():
            for p in d.glob("*.md"):
                if p.stem.isdigit():
                    nums.add(int(p.stem))
    for p in _card_files(rootp):
        nums.add(int(p.stem))
    for a in anchors:
        if a.get("scope") == "chapter" and a.get("chapter"):
            nums.add(int(a["chapter"]))

    if not nums:
        issues.append({
            "code": "no_chapters",
            "detail": "回归锚/原句锁定已启用，但找不到任何章节正文"
                      "（data/chapters/{refined,checked,raw}/NN.md 都没有）—— 未核，不当作通过",
        })
        res.update({"ok": False, "issues": issues, "warnings": warnings})
        return res

    texts = {}
    n_locked = 0
    for n in sorted(nums):
        try:
            text, layer = chapter_text(rootp, n)
        except Exception as e:                                 # noqa: BLE001
            text, layer = "", ""
            issues.append({"code": "chapter_unreadable", "chapter": n,
                           "detail": "第%d章正文读不出（%s: %s）" % (n, type(e).__name__, str(e)[:120])})
        card_res = fact_ledger.load_card(rootp, n)
        warnings.extend(card_res.get("warnings") or [])
        card = None
        if card_res.get("exists") and not card_res.get("ok"):
            issues.append({"code": "bad_chapter_card", "chapter": n,
                           "detail": "第%d章裁定卡读不出：%s"
                                     % (n, card_res.get("error") or "未知错误")})
        elif card_res.get("ok"):
            card = card_res.get("card")
        quotes, _bad = _quote_list(card.get("locked_quotes")) if isinstance(card, dict) else ([], "")
        n_locked += len(quotes)
        has_chapter_scope = any(a["scope"] == "chapter" and a["chapter"] == n for a in anchors)
        if not str(text or "").strip():
            if quotes or has_chapter_scope:
                issues.append({
                    "code": "no_chapter_text", "chapter": n,
                    "detail": "第%d章有锁定句/章锚但找不到正文（data/chapters/{refined,checked,raw}）"
                              "—— 未核，不当作通过" % n,
                })
            continue
        texts[n] = text
        res["chapters"].append({"chapter": n, "layer": layer})
        issues.extend(_chapter_issues(anchors, n, _norm(text), card))

    # 书级 must_exist：全书画一起看
    all_norm = [(_norm(t)) for t in texts.values()]
    for a in anchors:
        if a["scope"] != "book" or a["kind"] != KIND_MUST_EXIST:
            continue
        target = _norm(a["text"])
        if not any(target in nt for nt in all_norm):
            note = ("（%s）" % a["note"]) if a.get("note") else ""
            issues.append({
                "code": "anchor_missing", "anchor_id": a["id"], "chapter": None,
                "text": a["text"],
                "detail": "回归锚丢失：全书中找不到“%s”%s" % (a["text"], note),
            })
    if len(texts) < len(nums):
        warnings.append("有 %d 章找不到正文，书级回归锚未全核" % (len(nums) - len(texts)))

    res.update({"ok": not issues, "issues": issues, "warnings": warnings,
                "anchors": len(anchors), "locked_quotes": n_locked})
    return res


def summary(result):
    """一行摘要（供 CLI / 导出 / 收尾闸共用）。"""
    r = result or {}
    if not r.get("active"):
        return "回归锚/作者原句锁定未配置 —— 未生效（不是通过）"
    if r.get("ok"):
        if "chapters" in r:
            return ("回归锚/作者原句锁定通过（锚 %s 条 · 锁定原句 %s 句 · 章 %s）"
                    % (r.get("anchors", "?"), r.get("locked_quotes", "?"),
                       len(r.get("chapters") or [])))
        return "回归锚/作者原句锁定通过（第%s章）" % (
            r.get("chapter") if r.get("chapter") is not None else "?")
    its = r.get("issues") or []
    return "回归锚/作者原句锁定未通过（%d 项）：%s" % (
        len(its), "；".join(str(i.get("detail") or "") for i in its[:3]))
