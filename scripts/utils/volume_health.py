# -*- coding: utf-8 -*-
"""开卷前体检（2026-12-22，12-13 报告卡 6）。

开始某一卷之前，读卡 1–5 的产出，对该卷的每个**参与实体**做只读体检：
输出实体类型、编号、名称、问题列表、阻断来源编号。没有问题的实体不出现在结果里。
体检不改任何记录 / 正文 / 设定 / 状态卡。

## 参与实体怎么来

- 该卷分卷状态卡（`layered_cards.entity_states.volume.<卷>.*`）里的实体编号；
- `chapter_scopes` 里属于该卷的章（卷字段等于该卷，或其篇/场景属于该卷）的
  `participants`；
- 这些章里章后记录（事件/章报告 `related_entities`、状态变化 `subject_id` /
  `object_id`）引用的实体编号。

## 六种问题原因（判定逻辑为墨坊自行实现；报告未给细节）

| 原因 | 键 | 判定 |
|---|---|---|
| 资料不存在 | `missing_source` | 实体编号在设定集/规则表的实体注册表里查不到 |
| 未认领 | `unclaimed` | 角色/势力在注册表里存在，但该卷没有作者确认的分卷状态卡 |
| 早于起点 | `before_start` | 该卷起点章（`chapter_scopes` 里该卷最小章号，或显式传入）之前锚定的证据记录仍在引用该实体 |
| 已作废 | `voided` | 该卷里引用该实体的章后记录被作废 |
| 需要复核 | `needs_review` | 该卷里引用该实体的章后记录正文已变、需复核 |
| 引用了未解决的对象 | `unresolved_reference` | 该卷里引用该实体的记录还引用了注册表里查不到的实体编号（`related_entities` / `object_id`） |

每条问题的 `source_ids` 是阻断来源编号：实体编号、`volume:<卷>`、记录编号（`ev-/rp-/sc-`）、
或查不到的对象编号。同一实体同一原因合并成一条（多个来源编号并列）。
位置/物品/概念没有分卷状态卡（卡 5 只给角色和势力），所以不判“未认领”。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

from utils import chapter_records as cr
from utils import entity_registry as er
from utils import layered_cards as lc

REASON_ORDER = (
    "missing_source", "unclaimed", "before_start", "voided", "needs_review",
    "unresolved_reference",
)
REASON_LABELS = {
    "missing_source": "资料不存在",
    "unclaimed": "未认领",
    "before_start": "早于起点",
    "voided": "已作废",
    "needs_review": "需要复核",
    "unresolved_reference": "引用了未解决的对象",
}
_STATE_CARD_KINDS = ("character", "faction")


class HealthError(ValueError):
    """体检参数/来源不合法。"""


def _norm_volume(value: Any) -> str:
    if isinstance(value, bool) or value is None:
        raise HealthError("卷编号不能为空")
    s = str(value).strip()
    if not s:
        raise HealthError("卷编号不能为空")
    return s


def _scope_id(value: Any) -> str:
    return "" if value is None else str(value).strip()


def _belongs_to_volume(cards: Dict[str, Any], entry: Dict[str, Any], volume: str) -> bool:
    if not isinstance(entry, dict):
        return False
    if _scope_id(entry.get("volume")) == volume:
        return True
    planning = cards.get("planning") or {}
    part_id = _scope_id(entry.get("part"))
    if part_id:
        p = (planning.get("part") or {}).get(part_id)
        if isinstance(p, dict) and _scope_id(p.get("volume")) == volume:
            return True
    scene_id = _scope_id(entry.get("scene"))
    if scene_id:
        s = (planning.get("scene") or {}).get(scene_id)
        if isinstance(s, dict) and _scope_id(s.get("volume")) == volume:
            return True
    return False


def _chapter_no(value: Any) -> Optional[int]:
    try:
        n = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    return n if n > 0 else None


def _anchor_chapter(anchor: Any) -> Optional[int]:
    if not isinstance(anchor, dict):
        return None
    cid = str(anchor.get("chapter_id") or "").strip()
    if cid.lower().startswith("ch") and cid[2:].isdigit():
        return int(cid[2:])
    if cid.isdigit():
        return int(cid)
    return None


def mapped_chapters(cards: Dict[str, Any], volume: str) -> List[int]:
    """该卷映射到的章号（升序）。"""
    out = []
    for key, entry in (cards.get("chapter_scopes") or {}).items():
        n = _chapter_no(key)
        if n is not None and _belongs_to_volume(cards, entry, volume):
            out.append(n)
    return sorted(set(out))


def list_volumes(root: str | Path = ".") -> Dict[str, Any]:
    """列出可体检的卷编号（规划卷 + 状态卡卷 + 章段映射卷）。只读。"""
    cards = lc.load_cards(root)
    vols = set()
    vols.update(str(k) for k in (cards.get("planning", {}).get("volume") or {}))
    vols.update(str(k) for k in (cards.get("entity_states", {}).get("volume") or {}))
    for entry in (cards.get("chapter_scopes") or {}).values():
        if isinstance(entry, dict):
            v = _scope_id(entry.get("volume"))
            if v:
                vols.add(v)
    return {"volumes": sorted(vols, key=lambda x: (not x.isdigit(), int(x) if x.isdigit() else 0, x)),
            "cards_exists": bool(cards.get("exists"))}


def _record_refs(rec: Dict[str, Any], bucket: str) -> List[str]:
    refs: List[str] = []
    if bucket == "state_changes":
        for k in ("subject_id", "object_id"):
            v = rec.get(k)
            if isinstance(v, str) and v.strip():
                refs.append(v.strip())
    else:
        for v in rec.get("related_entities") or []:
            if isinstance(v, str) and v.strip():
                refs.append(v.strip())
    return refs


def _records_for_volume(root: str | Path, cards: Dict[str, Any], volume: str) -> List[Dict[str, Any]]:
    """该卷章段映射里的全部章后记录（只读），附 record_type / refs。"""
    out: List[Dict[str, Any]] = []
    for n in mapped_chapters(cards, volume):
        try:
            view = cr.get_chapter_records(root, n)
        except cr.RecordError as e:
            raise HealthError("第 %d 章章后记录读不出来（%s）" % (n, str(e)[:120]))
        for bucket, label in (("events", "event"), ("reports", "report"),
                              ("state_changes", "state_change")):
            for rec in view.get(bucket) or []:
                if not isinstance(rec, dict):
                    continue
                out.append({
                    "id": rec.get("id"),
                    "chapter": rec.get("chapter", n),
                    "type": label,
                    "refs": _record_refs(rec, bucket),
                    "is_voided": bool(rec.get("is_voided")),
                    "needs_review": bool(rec.get("needs_review")),
                    "anchor_chapter": _anchor_chapter(rec.get("evidence")),
                })
    return out


def check_volume(root: str | Path = ".", volume: Any = None,
                 start_chapter: Any = None) -> Dict[str, Any]:
    """体检一个卷。只读；返回 {volume, start_chapter, entities, summary, notes, ...}。"""
    vol = _norm_volume(volume)
    rootp = Path(root)
    cards = lc.load_cards(rootp)
    reg_full = er.load_registry(rootp)
    registry = {e["id"]: e for e in reg_full.get("entities") or []}
    notes: List[str] = []
    if not cards.get("exists"):
        notes.append("还没有分层状态卡（data/state/layered_cards.json），体能读到的只有章后记录。")
    if not reg_full.get("exists"):
        notes.append("读不到实体注册表（设定集缺失或读不出来）：所有参与实体都会判为资料不存在。")

    chapters = mapped_chapters(cards, vol)
    sc = None
    if start_chapter not in (None, ""):
        try:
            sc = int(start_chapter)
            if sc <= 0:
                raise ValueError
        except (TypeError, ValueError):
            raise HealthError("start_chapter 必须是从 1 开始的整数")
    elif chapters:
        sc = min(chapters)
    else:
        notes.append("该卷没有章段映射（chapter_scopes），起始章未知：不判“早于起点”。")

    records = _records_for_volume(rootp, cards, vol)
    state_cards = ((cards.get("entity_states") or {}).get("volume") or {}).get(vol) or {}
    if not isinstance(state_cards, dict):
        state_cards = {}

    participants: List[str] = []
    for eid in state_cards:
        if eid not in participants:
            participants.append(str(eid))
    for key, entry in (cards.get("chapter_scopes") or {}).items():
        if _chapter_no(key) is not None and _belongs_to_volume(cards, entry, vol):
            for pid in entry.get("participants") or []:
                if isinstance(pid, str) and pid.strip() and pid.strip() not in participants:
                    participants.append(pid.strip())
    for rec in records:
        for ref in rec["refs"]:
            if ref not in participants:
                participants.append(ref)
    if not participants:
        notes.append("这一卷没有参与实体（没有状态卡、章段映射的 participants 或章后记录引用）。")

    entities_out: List[Dict[str, Any]] = []
    by_reason: Dict[str, int] = {r: 0 for r in REASON_ORDER}
    for eid in participants:
        ent = registry.get(eid)
        problems: List[Dict[str, Any]] = []

        def add(reason: str, source_ids: List[str], message: str) -> None:
            for p in problems:
                if p["reason"] == reason:
                    for s in source_ids:
                        if s not in p["source_ids"]:
                            p["source_ids"].append(s)
                    return
            problems.append({
                "reason": reason,
                "label": REASON_LABELS[reason],
                "message": message,
                "source_ids": list(source_ids),
            })

        mine = [r for r in records if eid in r["refs"]]
        # 1) 资料不存在
        if ent is None:
            add("missing_source", [eid],
                "实体资料不存在：设定集/规则表里查不到这个编号")
        # 2) 未认领（角色 / 势力要有本卷分卷状态卡）
        if ent is not None and ent.get("kind") in _STATE_CARD_KINDS and eid not in state_cards:
            add("unclaimed", ["volume:%s" % vol],
                "本卷还没有作者确认的分卷状态卡（%s）" % ent.get("kind_label", ent.get("kind")))
        # 3) 早于起点
        if sc is not None:
            early = [r for r in mine
                     if r.get("anchor_chapter") is not None and r["anchor_chapter"] < sc]
            if early:
                add("before_start", [str(r["id"]) for r in early],
                    "引用该实体的记录原文证据锚定在第 %s 章，早于本卷起点第 %d 章"
                    % ("、".join(str(r["anchor_chapter"]) for r in early), sc))
        # 4) 已作废
        voided = [r for r in mine if r.get("is_voided")]
        if voided:
            add("voided", [str(r["id"]) for r in voided],
                "引用该实体的章后记录已作废（原记录保留，不再作为依据）")
        # 5) 需要复核
        review = [r for r in mine if r.get("needs_review")]
        if review:
            add("needs_review", [str(r["id"]) for r in review],
                "引用该实体的章后记录正文已变化，原文证据需要复核")
        # 6) 引用了未解决的对象
        unresolved: List[str] = []
        for r in mine:
            for ref in r["refs"]:
                if ref not in registry and ref not in unresolved:
                    unresolved.append(ref)
        if unresolved:
            add("unresolved_reference", unresolved,
                "相关记录引用了注册表里查不到的对象：%s" % "、".join(unresolved))

        if not problems:
            continue
        ordered = sorted(problems, key=lambda p: REASON_ORDER.index(p["reason"]))
        for p in ordered:
            by_reason[p["reason"]] = by_reason.get(p["reason"], 0) + 1
        entities_out.append({
            "entity_type": (ent or {}).get("kind") or "",
            "entity_type_label": (ent or {}).get("kind_label") or "未知",
            "entity_id": eid,
            "name": (ent or {}).get("name") or "",
            "problems": ordered,
        })

    start_cards = sorted(((cards.get("planning") or {}).get("volume") or {}))
    notes_final = list(notes)
    if vol not in start_cards:
        notes_final.append("该卷没有规划卡（planning.volume.%s），卷级资料不完整。" % vol)
    return {
        "volume": vol,
        "start_chapter": sc,
        "mapped_chapters": chapters,
        "participants": participants,
        "entities": entities_out,
        "summary": {
            "participants": len(participants),
            "entities_with_problems": len(entities_out),
            "healthy": len(participants) - len(entities_out),
            "problems": sum(len(e["problems"]) for e in entities_out),
            "by_reason": by_reason,
        },
        "notes": notes_final,
    }
