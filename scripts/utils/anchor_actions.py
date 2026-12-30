# -*- coding: utf-8 -*-
"""锚点动作 + 回退（P0-3 第三刀，2026-12-30）。

## 要解决的问题（OB35 §5 P0-3）

改稿动作不能是“整章覆盖”或“随口改一句”：每个写盘动作都应该是
`apply(anchor)` —— 先校验引文 + 段落 hash 命中，再原子替换那一处，落回执，
可以单条 / 批次 / 轮次回退。

## 动作契约

- 输入（apply）：`{chapter, quote, para_hash, new_text, reason, layer?, round_id?}`。
  - `quote` 必须在所选层（默认 refined > checked > raw）正文里**只出现一次**；
  - `para_hash` = 包含 quote 的段落归一后 sha256（`paragraph_hash` 提供同一实现）；
  - `reason` 必填（作者/外部为什么改这一句）；
  - 命中第 N 章裁定卡 `locked_quotes` 且未有授权（授权账本留待下一刀）→ **拒绝并写
    denied 回执**，正文不动；
  - 替换后除目标 quote 外正文逐字符不变；新增回归锚 issue（`anchor_guard.check_chapter`
    before/after 对比）→ 拒绝并写 denied 回执。
- 回执与备份：`data/canon/actions/<id>.json` + `<id>.before.md`（改动前该层全文，
  供回退比对）；写盘走 `utils.file_io.write_text`（原子），写后回读校验。
- 回退：
  - `revert(action_id)` 单条、`revert_batch(action_ids)` 批次（按时间倒序）、
    `revert_round(round_id)` 轮次；
  - 回退前要求当前正文 sha256 == 该动作 `after_sha`（后面还有动作时拒绝，避免盖掉
    后做的改动）；回退后文件 sha256 == 该动作 before 备份（硬判据）。
- 来源钩子：apply / revert 成功后调 `utils.provenance.record_layer_changes`（新句/
  改句记为“作者改动”），不覆盖旧标签。

## 边界

- 只做确定性文件动作，不调模型、不新增依赖、不改 `anchor_guard` 口径。
- 不改其他写入口（手改/采用候选仍走原路）；API 写端点归 GUI（见 `agent_guard`）。
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from pathlib import Path

from utils.file_io import read_text, write_text
from utils.text_norm import normalize_chinese_punctuation

ACTIONS_REL = Path("data") / "canon" / "actions"
CHAPTER_LAYERS = ("refined", "checked", "raw")


def actions_dir(root="."):
    return Path(root) / ACTIONS_REL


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


def _sha256_text(text):
    return hashlib.sha256(str(text if text is not None else "").encode("utf-8")).hexdigest()


def quote_hash(quote):
    """引文归一后的 sha256（与行/段 hash 同一口径）。"""
    return _sha256_text(_norm(quote))


def paragraph_hash(paragraph):
    """段落归一后的 sha256（与 apply 校验的 para_hash 同一实现）。"""
    return _sha256_text(_norm(paragraph))


def _paragraph_span(text, idx, quote_len):
    """包含 quote 的段落边界（以空行分段的近似）：返回 (start, end)。"""
    start = text.rfind("\n\n", 0, idx)
    start = 0 if start < 0 else start + 2
    end = text.find("\n\n", idx + quote_len)
    if end < 0:
        end = len(text)
    return start, end


def paragraph_of_quote(text, quote):
    idx = text.find(quote)
    if idx < 0:
        return ""
    s, e = _paragraph_span(text, idx, len(quote))
    return text[s:e].strip()


def _chapter_path(root, chapter, layer):
    return (Path(root) / "data" / "chapters" / layer
            / ("%02d.md" % int(chapter)))


def _pick_layer(root, chapter, layer=""):
    layers = [layer] if layer else list(CHAPTER_LAYERS)
    for d in layers:
        if d not in CHAPTER_LAYERS:
            return "", "layer 须为 raw / checked / refined"
        p = _chapter_path(root, chapter, d)
        if p.is_file():
            return d, ""
    return "", ("找不到第%d章正文（data/chapters/{refined,checked,raw}/%02d.md 都没有）"
                % (int(chapter), int(chapter)))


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


def _touches_locked(quote, locked_quotes):
    q = _norm(quote)
    if not q:
        return None
    for lq in locked_quotes:
        n = _norm(lq)
        if n and (n in q or q in n):
            return lq
    return None


def _locked_hits(quote, locked_quotes):
    q = _norm(quote)
    out = []
    if not q:
        return out
    seen = set()
    for lq in locked_quotes:
        n = _norm(lq)
        if n and (n in q or q in n) and n not in seen:
            seen.add(n)
            out.append(lq)
    return out


def _issue_keys(issues):
    return {(it.get("code"), it.get("anchor_id"), it.get("text"), it.get("chapter"))
            for it in (issues or [])}


def _anchor_new_issues(root, chapter, before_text, after_text):
    try:
        from utils import anchor_guard
        before = anchor_guard.check_chapter(root, chapter, text=before_text)
        after = anchor_guard.check_chapter(root, chapter, text=after_text)
        if not after.get("active"):
            return []
        old = _issue_keys(before.get("issues"))
        return [it for it in (after.get("issues") or [])
                if (it.get("code"), it.get("anchor_id"), it.get("text"),
                    it.get("chapter")) not in old]
    except Exception:                                          # noqa: BLE001
        return []


def _new_id():
    return "act-%s-%s" % (time.strftime("%Y%m%d-%H%M%S"),
                          hashlib.sha256(str(time.time_ns()).encode()).hexdigest()[:6])


def _round_id():
    return "rd-%s-%s" % (time.strftime("%Y%m%d-%H%M%S"),
                         hashlib.sha256(str(time.time_ns()).encode()).hexdigest()[:6])


def _receipt_path(root, action_id):
    return actions_dir(root) / ("%s.json" % action_id)


def _backup_path(root, action_id):
    return actions_dir(root) / ("%s.before.md" % action_id)


def _save_receipt(root, receipt):
    d = actions_dir(root)
    d.mkdir(parents=True, exist_ok=True)
    write_text(_receipt_path(root, receipt["id"]),
               json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
    return receipt


def _load_receipt(root, action_id):
    p = _receipt_path(root, action_id)
    if not p.is_file():
        return None, "回执不存在：%s" % action_id
    try:
        data = json.loads(read_text(p))
    except Exception as e:                                     # noqa: BLE001
        return None, "回执读不出（%s: %s）" % (type(e).__name__, str(e)[:120])
    return (data if isinstance(data, dict) else None), "" if isinstance(data, dict) else "回执不是对象"


def list_actions(root=".", chapter=None):
    """列回执（只读）。坏 JSON 的条目不丢，带 `bad` 标记。"""
    d = actions_dir(root)
    out = []
    if not d.is_dir():
        return out
    for p in sorted(d.glob("*.json")):
        try:
            data = json.loads(read_text(p))
            if not isinstance(data, dict):
                raise ValueError("不是对象")
        except Exception as e:                                 # noqa: BLE001
            data = {"id": p.stem, "bad": True,
                    "error": "%s: %s" % (type(e).__name__, str(e)[:120])}
        if chapter is not None:
            try:
                if int(data.get("chapter") or 0) != int(chapter):
                    continue
            except (TypeError, ValueError):
                continue
        out.append(data)
    out.sort(key=lambda x: (float(x.get("ts") or 0), str(x.get("id") or "")))
    return out


def _deny(root, chapter, layer, quote, para_hash, new_text, reason,
          status, detail, round_id=""):
    rid = _new_id()
    rec = {
        "id": rid, "round_id": round_id or _round_id(), "at": _now(),
        "ts": _ts(),
        "chapter": int(chapter), "layer": layer or "", "quote": quote,
        "quote_hash": quote_hash(quote) if quote else "",
        "para_hash": para_hash or "", "new_text": new_text, "reason": reason or "",
        "status": status, "detail": detail,
    }
    _save_receipt(root, rec)
    return False, rec


def apply(root, chapter, quote, para_hash, new_text, reason,
          layer="", round_id="", auth_id=""):
    """按锚点原子替换一处引文；写回执 + before 备份。返回 `(ok, receipt)`。"""
    try:
        ch = int(chapter)
    except (TypeError, ValueError):
        return False, {"ok": False, "error": "chapter 必须为正整数"}
    if ch < 1:
        return False, {"ok": False, "error": "chapter 必须为正整数"}
    quote = str(quote or "")
    reason = str(reason or "").strip()
    if not quote:
        return False, {"ok": False, "error": "quote 必填（要改的那句原文）"}
    if not isinstance(new_text, str):
        return False, {"ok": False, "error": "new_text 必须是字符串"}
    if not str(para_hash or "").strip():
        return False, {"ok": False, "error": "para_hash 必填（包含 quote 的段落 hash）"}
    if not reason:
        return False, {"ok": False, "error": "reason 必填（为什么改这一句）"}

    lay, msg = _pick_layer(root, ch, layer)
    if not lay:
        return False, {"ok": False, "error": msg}
    p = _chapter_path(root, ch, lay)
    try:
        before_text = read_text(p)
    except Exception as e:                                     # noqa: BLE001
        return False, {"ok": False, "error": "第%d章正文读不出（%s: %s）"
                       % (ch, type(e).__name__, str(e)[:120])}
    before_sha = _sha256_text(before_text)

    idx = before_text.find(quote)
    if idx < 0:
        ok, rec = _deny(root, ch, lay, quote, para_hash, new_text, reason,
                        "rejected_not_found", "quote 在正文里找不到", round_id)
        return ok, rec
    if before_text.find(quote, idx + 1) >= 0:
        ok, rec = _deny(root, ch, lay, quote, para_hash, new_text, reason,
                        "rejected_ambiguous", "quote 在正文里出现不止一次，锚不唯一", round_id)
        return ok, rec
    para = paragraph_of_quote(before_text, quote)
    actual_hash = paragraph_hash(para)
    if actual_hash != str(para_hash).strip():
        ok, rec = _deny(root, ch, lay, quote, para_hash, new_text, reason,
                        "rejected_hash_mismatch",
                        "para_hash 不匹配（当前段落 hash=%s）—— 段落变过，拒绝按旧引文替换"
                        % actual_hash[:16], round_id)
        return ok, rec

    locked = _locked_quotes(root, ch)
    hits = _locked_hits(quote, locked)
    auth_item = None
    if hits:
        if len(hits) > 1:
            ok, rec = _deny(root, ch, lay, quote, para_hash, new_text, reason,
                            "denied_locked",
                            "本次同时命中多条作者原句锁定（%s），请拆开替换后分别授权"
                            % "、".join(str(x)[:30] for x in hits[:3]), round_id)
            return ok, rec
        from utils import lock_auth as _la
        ok_auth, auth_res = _la.check_authorization(
            root, auth_id, ch, hits[0], new_text)
        if not ok_auth:
            ok, rec = _deny(root, ch, lay, quote, para_hash, new_text, reason,
                            "denied_locked",
                            "命中作者原句锁定：%s（%s）" % (hits[0], auth_res), round_id)
            return ok, rec
        auth_item = auth_res

    after_text = before_text[:idx] + new_text + before_text[idx + len(quote):]
    if (after_text[:idx] != before_text[:idx]
            or after_text[idx + len(new_text):] != before_text[idx + len(quote):]):
        ok, rec = _deny(root, ch, lay, quote, para_hash, new_text, reason,
                        "rejected_non_target_change",
                        "替换后目标段外出现字符变化，拒绝", round_id)
        return ok, rec

    new_issues = _anchor_new_issues(root, ch, before_text, after_text)
    if auth_item:
        # 作者已授权改这条锁定句：它“从正文里消失”是新检查预期结果，不当作回归。
        _auth_lq = _norm(auth_item.get("locked_quote"))
        new_issues = [it for it in new_issues
                      if not (it.get("code") == "locked_quote_missing"
                              and _norm(it.get("text")) == _auth_lq)]
    if new_issues:
        ok, rec = _deny(root, ch, lay, quote, para_hash, new_text, reason,
                        "denied_anchor_regression",
                        "这次替换会产生新的回归锚 issue：%s"
                        % "；".join(str(x.get("detail") or x.get("code") or "")
                                    for x in new_issues[:3]), round_id)
        return ok, rec

    rid = _new_id()
    backup = _backup_path(root, rid)
    backup.parent.mkdir(parents=True, exist_ok=True)
    write_text(backup, before_text)
    after_sha = _sha256_text(after_text)
    receipt = {
        "id": rid, "round_id": round_id or _round_id(), "at": _now(),
        "ts": _ts(),
        "chapter": ch, "layer": lay, "quote": quote,
        "quote_hash": quote_hash(quote), "para_hash": para_hash,
        "new_text": new_text, "reason": reason,
        "before_sha": before_sha, "after_sha": after_sha,
        "status": "applied", "backup": "data/canon/actions/%s.before.md" % rid,
    }
    if auth_item:
        receipt["auth_id"] = auth_item.get("id") or ""
        receipt["auth_locked_quote"] = hits[0]
    try:
        write_text(p, after_text)
        got = read_text(p)
        if got != after_text or _sha256_text(got) != after_sha:
            write_text(p, before_text)
            ok, rec = _deny(root, ch, lay, quote, para_hash, new_text, reason,
                            "failed_write_verify",
                            "写后回读不一致，已恢复原正文", round_id)
            return ok, rec
    except Exception as e:                                     # noqa: BLE001
        try:
            write_text(p, before_text)
        except Exception:                                      # noqa: BLE001
            pass
        ok, rec = _deny(root, ch, lay, quote, para_hash, new_text, reason,
                        "failed_write", "写正文失败：%s: %s"
                        % (type(e).__name__, str(e)[:120]), round_id)
        return ok, rec

    _save_receipt(root, receipt)
    if auth_item:
        try:
            from utils import lock_auth as _la
            _mok, _minfo = _la.mark_used(root, auth_item["id"], rid)
            if not _mok:
                receipt["auth_warning"] = "授权消费未记入：%s" % (_minfo,)
            else:
                receipt["auth_used"] = True
        except Exception as _ae:                                # noqa: BLE001
            receipt["auth_warning"] = "授权消费失败：%s: %s" % (
                type(_ae).__name__, str(_ae)[:120])
        _save_receipt(root, receipt)
    try:
        from utils import provenance as _pv
        _pv.record_change(root, ch, before_text, after_text,
                          _pv.SOURCE_AUTHOR_EDIT,
                          old_default=_pv.default_for_layer(lay))
    except Exception:                                          # noqa: BLE001
        receipt["provenance_warning"] = "逐句来源未记入（不影响本次动作）"
        _save_receipt(root, receipt)
    return True, receipt


def revert(root, action_id, by=""):
    """单条回退：当前正文 hash 必须等于该动作 after_sha；回退后 hash == before 备份。"""
    rec, err = _load_receipt(root, action_id)
    if not rec:
        return False, {"ok": False, "error": err}
    if rec.get("bad"):
        return False, {"ok": False, "error": rec.get("error") or "回执读不出"}
    if rec.get("status") != "applied":
        return False, {"ok": False, "error": "这个动作不是 applied 状态（当前 %s）"
                       % rec.get("status")}
    ch = int(rec.get("chapter") or 0)
    lay = str(rec.get("layer") or "")
    if ch < 1 or lay not in CHAPTER_LAYERS:
        return False, {"ok": False, "error": "回执缺 chapter/layer"}
    p = _chapter_path(root, ch, lay)
    if not p.is_file():
        return False, {"ok": False, "error": "找不到第%d章 %s 层正文" % (ch, lay)}
    cur = read_text(p)
    if _sha256_text(cur) != rec.get("after_sha"):
        return False, {"ok": False,
                       "error": "当前正文已不是这个动作之后的版本（后面还有动作或已手改），"
                                "请先回退后续动作"}
    bp = _backup_path(root, action_id)
    if not bp.is_file():
        return False, {"ok": False, "error": "缺 before 备份，无法回退：%s" % bp.name}
    before_text = read_text(bp)
    if _sha256_text(before_text) != rec.get("before_sha"):
        return False, {"ok": False, "error": "before 备份与回执 hash 不一致，拒绝回退"}
    write_text(p, before_text)
    got = read_text(p)
    if _sha256_text(got) != rec.get("before_sha"):
        return False, {"ok": False, "error": "回退后正文 hash 与备份不一致"}
    rec.update({"status": "reverted", "reverted_at": _now(), "reverted_by": by or ""})
    auth_warning = ""
    if rec.get("auth_id"):
        try:
            from utils import lock_auth as _la
            _aok, _ainfo = _la.mark_available(root, rec.get("auth_id"), action_id)
            if not _aok:
                auth_warning = "授权恢复未记入：%s" % (_ainfo,)
        except Exception as _ae:                                # noqa: BLE001
            auth_warning = "授权恢复失败：%s: %s" % (
                type(_ae).__name__, str(_ae)[:120])
    if auth_warning:
        rec["auth_warning"] = auth_warning
    _save_receipt(root, rec)
    try:
        from utils import provenance as _pv
        _pv.record_change(root, ch, cur, before_text,
                          _pv.SOURCE_AUTHOR_EDIT,
                          old_default=_pv.default_for_layer(lay))
    except Exception:                                          # noqa: BLE001
        pass
    return True, {"ok": True, "id": action_id, "chapter": ch, "layer": lay,
                  "sha256": rec.get("before_sha"), "status": "reverted"}


def revert_batch(root, action_ids, by=""):
    """批次回退：按 at/id 倒序逐条回退；任一条失败即停并报已成功列表。"""
    recs = []
    for aid in action_ids or []:
        rec, err = _load_receipt(root, str(aid))
        if not rec:
            return False, {"ok": False, "error": err, "reverted": recs}
        recs.append(rec)
    recs.sort(key=lambda x: (float(x.get("ts") or 0), str(x.get("id") or "")),
              reverse=True)
    done = []
    for rec in recs:
        ok, info = revert(root, rec["id"], by=by)
        if not ok:
            return False, {"ok": False, "error": info.get("error") or "回退失败",
                           "reverted": done, "failed": rec.get("id")}
        done.append(rec["id"])
    return True, {"ok": True, "reverted": done}


def revert_round(root, round_id, by=""):
    """按轮次回退：该 round 内所有 applied 动作按时间倒序逐条回退。"""
    if not str(round_id or "").strip():
        return False, {"ok": False, "error": "round_id 必填"}
    ids = [x["id"] for x in list_actions(root)
           if str(x.get("round_id") or "") == str(round_id)
           and x.get("status") == "applied" and x.get("id")]
    if not ids:
        return False, {"ok": False, "error": "这一轮没有可回退的 applied 动作：%s" % round_id}
    return revert_batch(root, ids, by=by)
