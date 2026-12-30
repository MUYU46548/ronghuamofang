# -*- coding: utf-8 -*-
"""锁定句授权账本（P0-3 第四刀，2026-12-30）。

## 要治的病（OB35 §5 P0-3）

“锁定句要改必须 **证据 + 裁判源 + 作者点头**”——上一刀 `anchor_actions.apply`
命中裁定卡 `locked_quotes` 一律拒绝；本刀补上“作者点头”的留档：

- 数据：`data/canon/lock_authorizations.json`
  ```json
  {"version": 1, "authorizations": [
    {"id": "la-...", "at": "...", "ts": ..., "chapter": 1,
     "locked_quote": "作者原句", "replacement": "",
     "evidence": "…（哪里的证据）", "arbiter": "…（裁判源）",
     "reason": "…", "authorized_by": "作者",
     "status": "authorized", "used_by_action": ""}
  ]}
  ```
- 写入（作者动作，GUI 双因子 + 禁名单）：`authorize(root, chapter, locked_quote,
  evidence, arbiter, authorized_by, reason="", replacement="")`。校验：
  chapter 正整数；`locked_quote` **必须是第 N 章裁定卡现算 `locked_quotes` 里的一句**
  （归一后匹配）；`evidence` / `arbiter` / `authorized_by` 非空；缺项拒收不写盘。
- 消费：`anchor_actions.apply(..., auth_id=...)` 命中锁定句时调用 `check(...)`；
  只有 `status == authorized`、同章、同锁定句、三要素完整（且若授权绑定了 replacement
  则新文本一致）的授权才放行；apply 成功后 `mark_used` → `status=used` +
  `used_by_action=<动作 id>`，同一授权不能再用。
- 回退：`anchor_actions.revert` 成功时 `mark_available` 恢复 `authorized`（改回去后
  锁定句恢复原样，授权不浪费）。
- 读口：`GET /canon/lock/authorizations?chapter=N`（只读）。

## 边界

- 只做确定性账本，不改正文、不调模型、不新增依赖。
- 坏 JSON 明确报读不出，不冒充空账；备份进 `data/canon/history/`（留 10 份）。
- 不做界面；不改 `anchor_guard` 的检查口径。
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

LOCK_AUTH_REL = Path("data") / "canon" / "lock_authorizations.json"
HISTORY_REL = Path("data") / "canon" / "history"
MAX_HISTORY = 10


def path(root="."):
    return Path(root) / LOCK_AUTH_REL


def _now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _ts():
    return time.time_ns()


def _norm(text):
    s = str(text if text is not None else "")
    try:
        s = normalize_chinese_punctuation(s)
    except Exception:                                          # noqa: BLE001
        pass
    return re.sub(r"\s+", "", s)


def _backup(root, p):
    p = Path(p)
    if not p.is_file():
        return
    d = Path(root) / HISTORY_REL
    d.mkdir(parents=True, exist_ok=True)
    dest = d / ("%s_%s%s" % (p.stem, time.strftime("%Y%m%d_%H%M%S"), p.suffix))
    n = 1
    while dest.exists():
        dest = d / ("%s_%s_%d%s" % (p.stem, time.strftime("%Y%m%d_%H%M%S"), n, p.suffix))
        n += 1
    shutil.copy2(p, dest)
    mine = sorted(d.glob("%s_*%s" % (p.stem, p.suffix)))
    for old in mine[:-MAX_HISTORY]:
        try:
            old.unlink()
        except OSError:
            pass


def _save(root, items):
    p = path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    _backup(root, p)
    write_text(p, json.dumps({"version": 1, "authorizations": items},
                             ensure_ascii=False, indent=2) + "\n")
    return p


def load(root="."):
    """读授权账。返回 `{exists, ok, items, error}`（不抛，坏 JSON 显式报错）。"""
    p = path(root)
    res = {"exists": p.is_file(), "ok": True, "items": [], "error": ""}
    if not p.is_file():
        return res
    try:
        data = json.loads(read_text(p))
    except Exception as e:                                     # noqa: BLE001
        res.update({"ok": False, "error": "lock_authorizations.json 读不出（%s: %s）"
                    % (type(e).__name__, str(e)[:120])})
        return res
    if isinstance(data, dict):
        raw = data.get("authorizations")
    elif isinstance(data, list):
        raw = data
    else:
        raw = None
    if not isinstance(raw, list):
        res.update({"ok": False, "error": "lock_authorizations.json 顶层不是对象/列表"})
        return res
    items = []
    for i, it in enumerate(raw):
        if not isinstance(it, dict):
            res.update({"ok": False, "error": "authorizations[%d] 不是对象" % i})
            return res
        if not it.get("id"):
            res.update({"ok": False, "error": "authorizations[%d] 缺 id" % i})
            return res
        items.append(it)
    res["items"] = items
    return res


def _locked_quotes(root, chapter):
    try:
        from utils import fact_ledger, anchor_guard
        card = fact_ledger.load_card(root, chapter)
        if card.get("ok") and card.get("card"):
            quotes, _bad = anchor_guard._quote_list(
                (card.get("card") or {}).get("locked_quotes"))
            return quotes
    except Exception:                                          # noqa: BLE001
        pass
    return []


def _new_id():
    return "la-%s-%s" % (time.strftime("%Y%m%d-%H%M%S"),
                         hashlib.sha256(str(time.time_ns()).encode()).hexdigest()[:6])


def authorize(root, chapter, locked_quote, evidence, arbiter, authorized_by,
              reason="", replacement=""):
    """登记一条锁定句授权（作者动作）。返回 `(ok, item_or_error)`。"""
    try:
        ch = int(chapter)
    except (TypeError, ValueError):
        return False, "chapter 必须为正整数"
    if ch < 1:
        return False, "chapter 必须为正整数"
    lq = str(locked_quote or "").strip()
    ev = str(evidence or "").strip()
    ar = str(arbiter or "").strip()
    by = str(authorized_by or "").strip()
    if not lq:
        return False, "locked_quote 必填（要授权修改的锁定句原文）"
    if not ev:
        return False, "evidence 必填（证据在哪）"
    if not ar:
        return False, "arbiter 必填（裁判源是什么）"
    if not by:
        return False, "authorized_by 必填（谁点的头）"
    led = load(root)
    if not led["ok"]:
        return False, led["error"]
    quotes = _locked_quotes(root, ch)
    if not quotes:
        return False, "第%d章没有锁定原句，不需要授权" % ch
    nq = _norm(lq)
    matched = [q for q in quotes if _norm(q) == nq]
    if not matched:
        return False, "locked_quote 不是第%d章当前的锁定原句：%s" % (ch, lq[:80])
    item = {
        "id": _new_id(), "at": _now(), "ts": _ts(), "chapter": ch,
        "locked_quote": lq, "replacement": str(replacement or ""),
        "evidence": ev, "arbiter": ar, "reason": str(reason or ""),
        "authorized_by": by, "status": "authorized", "used_by_action": "",
    }
    items = list(led["items"]) + [item]
    _save(root, items)
    return True, item


def _find(items, auth_id):
    for it in items:
        if it.get("id") == auth_id:
            return it
    return None


def check_authorization(root, auth_id, chapter, locked_quote, replacement=""):
    """校验一条授权能否用于这次替换（只读，不消费）。返回 `(ok, item_or_error)`。"""
    if not str(auth_id or "").strip():
        return False, "缺 auth_id（改锁定句需要作者授权）"
    led = load(root)
    if not led["ok"]:
        return False, led["error"]
    it = _find(led["items"], str(auth_id))
    if not it:
        return False, "授权不存在：%s" % auth_id
    if it.get("status") != "authorized":
        return False, "授权不是可用状态（当前 %s，已关联动作 %s）" % (
            it.get("status"), it.get("used_by_action") or "-")
    try:
        if int(it.get("chapter") or 0) != int(chapter):
            return False, "授权章节不一致（授权第%s章，当前第%s章）" % (
                it.get("chapter"), chapter)
    except (TypeError, ValueError):
        return False, "授权记录缺 chapter"
    if _norm(it.get("locked_quote")) != _norm(locked_quote):
        return False, "授权锁定句不一致（授权改的是：%s）" % (
            str(it.get("locked_quote") or "")[:80])
    for key in ("evidence", "arbiter", "authorized_by"):
        if not str(it.get(key) or "").strip():
            return False, "授权缺必填项 %s（不是合法的作者授权）" % key
    rep = str(it.get("replacement") or "")
    if rep and str(new_text_or_empty(replacement)) != rep:
        return False, "授权的替换文本与本次不一致（授权只同意改成：%s）" % rep[:80]
    return True, it


def new_text_or_empty(v):
    return "" if v is None else str(v)


def mark_used(root, auth_id, action_id):
    led = load(root)
    if not led["ok"]:
        return False, led["error"]
    items = list(led["items"])
    it = _find(items, str(auth_id))
    if not it:
        return False, "授权不存在：%s" % auth_id
    if it.get("status") != "authorized":
        return False, "授权不是可用状态（当前 %s）" % it.get("status")
    it["status"] = "used"
    it["used_by_action"] = str(action_id or "")
    it["used_at"] = _now()
    _save(root, items)
    return True, it


def mark_available(root, auth_id, action_id):
    """回退该动作后恢复授权（只恢复由该 action 消费的那条）。"""
    if not str(auth_id or "").strip():
        return True, None
    led = load(root)
    if not led["ok"]:
        return False, led["error"]
    items = list(led["items"])
    it = _find(items, str(auth_id))
    if not it:
        return False, "授权不存在：%s" % auth_id
    if it.get("status") == "used" and it.get("used_by_action") == str(action_id or ""):
        it["status"] = "authorized"
        it["used_by_action"] = ""
        it["restored_at"] = _now()
        _save(root, items)
    return True, it


def list_authorizations(root=".", chapter=None):
    """列授权（只读）。返回 `(ok, items, error)`。"""
    led = load(root)
    if not led["ok"]:
        return False, [], led["error"]
    items = list(led["items"])
    if chapter is not None:
        try:
            items = [x for x in items if int(x.get("chapter") or 0) == int(chapter)]
        except (TypeError, ValueError):
            items = []
    items.sort(key=lambda x: (float(x.get("ts") or 0), str(x.get("id") or "")))
    return True, items, ""
