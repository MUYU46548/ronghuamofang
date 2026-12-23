# -*- coding: utf-8 -*-
"""写作上下文白名单组装（2026-12-22，12-13 报告卡 5）。

## 白名单（只送这些字段；内部字段一律不送）

- 当前段的规划卡（卷 / 篇 / 场景）：`premise`、`major_conflict`、
  `key_turning_points`、`start_state`、`end_state`，篇/场景另有 `continuity_notes`；
- 参与本段的实体资料：白名单化的实体档案（见 `ENTITY_PROFILE_FIELDS`）+
  该实体在**当前卷**的分卷状态卡，只取状态卡字段；调用方已有实体档案块时
  可传 `include_profiles=False`，只带分卷状态卡（实体名/类别仍随状态卡输出并记入清单）；
- 这些参与实体在**本章之前**的事实（来自 `story_state` 的死亡 / 失去物品 / 持有物品，
  按实体名筛选；`unknown_name` / `act` / `time` 不进）；
- 当前卷未收回的伏笔 + 所有超期伏笔，只取 `title` / `content`；
- 真实的 preceding 正文：上一章当前最高层正文（整段原文，不是摘要）。

**不送**：实体/卡片的 `id`、`volume`/`part`、`entity_id`、`kind`（内部类型）、
`locked`、`source`、`path`、`updated_at`、`anchor`、统计/审计字段、`chapter_scopes`。

## 输出

`build_context()` 返回：

    {
      "chapter": N, "scope": {...}, "participants": [...],
      "context": { "planning": ..., "entities": [...], "facts": [...],
                   "foreshadows": [...], "preceding": {...}|null },
      "block": "渲染后的白名单文本",
      "manifest": {
         "whitelist": {...}, "fields": [{section, field, item_id, chars}, ...],
         "violations": [], ...
      },
      "notes": [...]
    }

`manifest.fields` 是**实际送入模型的内容清单**：每行一个字段，`field` 必须在该
section 的白名单里，`violations` 必须为空。`block` 由 `context` 渲染，只有白名单字段；
manifest 的 `item_id` 只是清单的内部定位，不进 `block`。

## 边界

- 零模型、零新依赖、不写任何文件（读 layered_cards / setting / story_state /
  foreshadow_ledger / 章节正文，全部只读）；
- 参与实体优先取参数/`chapter_scopes.participants`；都没有时从本章大纲按实体名匹配
  （只认 character/location/faction/item，不猜规则/概念）；
- 本模块是可供写作/界面直接消费的白名单组装器（stage4 已在任务书里消费它的
  段，见 `stage4_writing._writing_context_block`）；当前段的卷/篇/场景可在
  `layered_cards.chapter_scopes` 里显式指定，或由调用参数传入。
  stage4 传 `include_profiles=False, include_preceding=False`：实体档案与上一章
  衔接由既有 `character_cards` / `world_context` / `prev_tail` 提供，避免同一份料喂两遍。
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from utils import entity_registry as er
from utils import evidence_anchor as ea
from utils import foreshadow_ledger as fl
from utils import layered_cards as lc
from utils import story_state as ss
from utils import world_rule_cards as wrc
from utils.setting_schema import normalize_character, normalize_period

ENTITY_PROFILE_FIELDS = (
    "name", "type", "role", "traits", "abilities", "relations",
    "summary", "period", "phases",
)
FACT_FIELDS = ("chapter", "kind", "subject", "item", "detail")
_FACT_KIND_LABEL = {"death": "死亡", "lose_item": "失去物品", "hold_item": "持有物品"}
_PARTICIPANT_KINDS = ("character", "location", "faction", "item", "concept")
_INFER_KINDS = ("character", "location", "faction", "item")

#: 唯一白名单表。manifest/渲染都从这里校验/读取；顺序也就是渲染顺序。
WHITELIST: Dict[str, Tuple[str, ...]] = {
    "planning.volume": tuple(lc.PLANNING_FIELDS["volume"]),
    "planning.part": tuple(lc.PLANNING_FIELDS["part"]),
    "planning.scene": tuple(lc.PLANNING_FIELDS["scene"]),
    "entity.profile": ENTITY_PROFILE_FIELDS,
    "entity.volume_state": tuple(lc.STATE_CARD_FIELDS),
    "entity.facts": FACT_FIELDS,
    "foreshadow": ("title", "content"),
    "world_rules": tuple(wrc.CARD_FIELDS),
    "preceding": ("text",),
}

_FIELD_LABELS = {
    "premise": "前提",
    "major_conflict": "主要冲突",
    "key_turning_points": "关键转折点",
    "start_state": "开始状态",
    "end_state": "结束状态",
    "continuity_notes": "连续性备注",
    "name": "姓名",
    "type": "类别",
    "role": "身份",
    "traits": "特征",
    "abilities": "能力",
    "relations": "关系",
    "summary": "简介",
    "period": "时期",
    "phases": "分期",
    "participation_scope": "参与程度",
    "current_goal": "当前目标",
    "planned_end_state": "计划结束状态",
    "arc_progress": "弧线进度",
    "psychological_state": "心理状态",
    "public_state": "公开状态",
    "hidden_state": "隐藏状态",
    "chapter": "章",
    "kind": "类型",
    "subject": "对象",
    "item": "物品",
    "detail": "说明",
}
_LEVEL_LABELS = {"volume": "卷", "part": "篇", "scene": "场景"}


class ContextError(ValueError):
    """上下文出参不合法（章号/参与实体/来源读不出来等）。"""


def _has_value(v: Any) -> bool:
    return v not in (None, "", [], {}, ())


def _chars(v: Any) -> int:
    if isinstance(v, (list, tuple)):
        return sum(len(str(x)) for x in v)
    return len(str(v)) if v is not None else 0


def _parse_chapter(value: Any) -> int:
    if isinstance(value, bool):
        raise ContextError("章号必须是从 1 开始的整数")
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise ContextError("章号必须是从 1 开始的整数")
    if n <= 0:
        raise ContextError("章号必须是从 1 开始的整数")
    return n


def _scope_str(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _read_outline(root: str | Path, n: int) -> str:
    d = Path(root) / "data" / "outline" / "chapters"
    if not d.is_dir():
        return ""
    for pat in ("%02d.md", "%d.md", "chapter_%02d.md", "chapter_%d.md"):
        p = d / (pat % n)
        if p.is_file():
            try:
                return p.read_text(encoding="utf-8")
            except OSError:
                return ""
    return ""


# ---------------------------------------------------------------- 参与实体
def _normalize_participants(registry: Dict[str, Dict[str, Any]], value: Any,
                            what: str = "participants") -> List[str]:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple)):
        raise ContextError("%s 必须是实体编号列表" % what)
    out: List[str] = []
    for raw in value:
        if not isinstance(raw, str) or not raw.strip():
            raise ContextError("%s 只能填已有实体编号；空值或非字符串不接受" % what)
        eid = raw.strip()
        ent = registry.get(eid)
        if not ent:
            raise ContextError("%s 里不是已有实体编号：%s（不能填名字）" % (what, eid))
        if ent.get("kind") not in _PARTICIPANT_KINDS:
            raise ContextError("%s 里的规则/未知类别不能当参与实体：%s" % (what, eid))
        if eid not in out:
            out.append(eid)
    return out


def _infer_participants(root: str | Path, n: int,
                        registry: Dict[str, Dict[str, Any]]) -> List[str]:
    text = _read_outline(root, n)
    if not text:
        return []
    out = []
    for eid, ent in registry.items():
        if ent.get("kind") not in _INFER_KINDS:
            continue
        name = str(ent.get("name") or "").strip()
        if len(name) >= 2 and name in text and eid not in out:
            out.append(eid)
    return out


# ---------------------------------------------------------------- 实体档案
def _string_list(value: Any) -> List[str]:
    if value is None or value is False:
        return []
    if isinstance(value, str):
        s = value.strip()
        return [s] if s else []
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, (list, tuple, set)):
        out = []
        for x in value:
            if isinstance(x, str) and x.strip():
                out.append(x.strip())
            elif isinstance(x, (int, float)) and not isinstance(x, bool):
                out.append(str(x))
            elif isinstance(x, dict):
                text = _relation_text(x)
                if text:
                    out.append(text)
        return out
    return []


def _relation_text(rel: Any) -> str:
    if isinstance(rel, dict):
        other = rel.get("to") or rel.get("target") or rel.get("name") or rel.get("who") \
            or rel.get("对象")
        kind = rel.get("type") or rel.get("kind") or rel.get("rel") or rel.get("关系")
        if other and kind:
            return "%s（%s）" % (str(other).strip(), str(kind).strip())
        if other:
            return str(other).strip()
        return ""
    if isinstance(rel, str):
        return rel.strip()
    return ""


def _phase_lines(entry: Any) -> Tuple[str, List[str]]:
    if not isinstance(entry, dict):
        return "", []
    p = normalize_period(entry)
    label = str(p.get("label") or "").strip()
    lines = []
    for ph in p.get("phases") or []:
        if not isinstance(ph, dict):
            continue
        era = str(ph.get("era") or "").strip()
        note = str(ph.get("note") or "").strip()
        bits = []
        if note:
            bits.append(note)
        for k, v in (ph.get("fields") or {}).items():
            if str(v).strip():
                bits.append("%s：%s" % (str(k).strip(), str(v).strip()))
        text = ("%s：" % era if era else "") + "；".join(bits)
        if text.strip():
            lines.append(text.strip())
    return label, lines


def _summary_from(raw: Dict[str, Any]) -> str:
    for k in ("description", "desc", "summary", "snippet", "简介", "说明", "描述",
              "内容", "body"):
        v = raw.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip()
    return ""


def _profile_from_entry(ent: Dict[str, Any], raw: Any) -> Dict[str, Any]:
    """把设定集原始条目压成实体档案白名单（内部 locked/source/id 不取）。"""
    kind = str(ent.get("kind") or "")
    name = str(ent.get("name") or "").strip()
    prof: Dict[str, Any] = {"name": name,
                            "type": er.KIND_LABELS.get(kind, kind)}
    if kind == "character" and isinstance(raw, dict):
        nc = normalize_character(raw) or {}
        role = str(nc.get("kind") or "").strip()
        if role:
            prof["role"] = role
        for key in ("traits", "abilities", "relations"):
            vals = _string_list(nc.get(key))
            if vals:
                prof[key] = vals
        if str(nc.get("snippet") or "").strip():
            prof["summary"] = str(nc["snippet"]).strip()
        label, phases = _phase_lines(raw)
    else:
        summary = ""
        traits = []
        abilities = []
        relations = []
        label, phases = "", []
        if isinstance(raw, str):
            m = re.match(r"^\s*([^:：]+?)\s*[:：]\s*(.+)$", raw, re.S)
            if m:
                summary = m.group(2).strip()
            elif raw.strip() and raw.strip() != name:
                summary = raw.strip()
        elif isinstance(raw, dict):
            summary = _summary_from(raw)
            traits = _string_list(raw.get("traits") or raw.get("tags")
                                  or raw.get("特征") or raw.get("性格"))
            abilities = _string_list(raw.get("abilities") or raw.get("skills")
                                     or raw.get("能力"))
            rels = raw.get("relations") or raw.get("relation") or raw.get("关系")
            if isinstance(rels, dict):
                relations = [x for x in (_relation_text({"to": k, "type": v})
                                         for k, v in rels.items()) if x]
            elif isinstance(rels, (list, tuple)):
                relations = [x for x in (_relation_text(r) for r in rels) if x]
            elif isinstance(rels, str) and rels.strip():
                relations = [rels.strip()]
            label, phases = _phase_lines(raw)
        if summary:
            prof["summary"] = summary
        if traits:
            prof["traits"] = traits
        if abilities:
            prof["abilities"] = abilities
        if relations:
            prof["relations"] = relations
    if label:
        prof["period"] = label
    if phases:
        prof["phases"] = phases
    return {k: prof[k] for k in ENTITY_PROFILE_FIELDS if _has_value(prof.get(k))}


# ---------------------------------------------------------------- 事实 / 伏笔 / preceding
def _facts_for(root: str | Path, n: int, participants: List[str],
               registry: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
    if not participants:
        return []
    names = {str((registry.get(pid) or {}).get("name") or "").strip()
             for pid in participants}
    names.discard("")
    try:
        state = ss.load_state(root)
    except Exception as e:                                   # noqa: BLE001
        raise ContextError("故事事实账本读不出来（%s: %s）"
                           % (type(e).__name__, str(e)[:120]))
    out, seen = [], set()
    for ev in state.get("events") or []:
        if not isinstance(ev, dict):
            continue
        try:
            ch = int(ev.get("chapter") or 0)
        except (TypeError, ValueError):
            continue
        typ = str(ev.get("type") or "")
        if ch <= 0 or ch >= n or typ not in _FACT_KIND_LABEL:
            continue
        who = str(ev.get("who") or "").strip()
        item = str(ev.get("item") or "").strip()
        if not (who or item):
            continue
        # 事实里提到的人/物都必须是本段参与实体；不把未参与实体的名字带进来。
        if (who and who not in names) or (item and item not in names):
            continue
        key = (ch, typ, who, item)
        if key in seen:
            continue
        seen.add(key)
        detail = str(ev.get("evidence") or "").strip() or _FACT_KIND_LABEL[typ]
        fact = {
            "chapter": ch,
            "kind": _FACT_KIND_LABEL[typ],
            "subject": who,
            "item": item,
            "detail": detail,
        }
        out.append({k: fact[k] for k in FACT_FIELDS if _has_value(fact.get(k))})
    return out


def _volume_scope_keys(cards: Dict[str, Any], scope: Dict[str, str]) -> set:
    """当前段所属卷 + 该卷下所有篇/场景 + 明确传入的篇/场景的 scope key。"""
    planning = cards.get("planning") or {}
    vol, part, scene = scope.get("volume", ""), scope.get("part", ""), scope.get("scene", "")
    if not vol and part:
        pc = (planning.get("part") or {}).get(part)
        if isinstance(pc, dict):
            vol = str(pc.get("volume") or "")
    if not vol and scene:
        sc = (planning.get("scene") or {}).get(scene)
        if isinstance(sc, dict):
            vol = str(sc.get("volume") or "")
    keys = set()
    if vol:
        keys.add("volume:%s" % vol)
        for pid, pc in (planning.get("part") or {}).items():
            if isinstance(pc, dict) and str(pc.get("volume") or "") == vol:
                keys.add("part:%s" % pid)
        for sid, sc in (planning.get("scene") or {}).items():
            if isinstance(sc, dict) and str(sc.get("volume") or "") == vol:
                keys.add("scene:%s" % sid)
    if part:
        keys.add("part:%s" % part)
        scopes_part = set()
        for sid, sc in (planning.get("scene") or {}).items():
            if isinstance(sc, dict) and str(sc.get("part") or "") == part:
                keys.add("scene:%s" % sid)
                scopes_part.add(sid)
    if scene:
        keys.add("scene:%s" % scene)
    return keys


def _pos_key(pos: Any) -> str:
    if not pos:
        return ""
    try:
        return fl.scope_key(pos)
    except Exception:                                        # noqa: BLE001
        return ""


def _collect_foreshadows(root: str | Path, cards: Dict[str, Any],
                         scope: Dict[str, str]) -> Tuple[List[Dict[str, Any]], List[str]]:
    notes = []
    try:
        data = fl.list_ledger(root)
    except Exception as e:                                   # noqa: BLE001
        raise ContextError("伏笔账本读不出来（%s: %s）"
                           % (type(e).__name__, str(e)[:120]))
    records = data.get("records") or []
    overdue_ids = set(data.get("overdue_ids") or [])
    scope_keys = _volume_scope_keys(cards, scope)
    active = []
    for r in records:
        if not isinstance(r, dict):
            continue
        if r.get("status") not in ("planned", "planted"):
            continue
        if scope_keys:
            keys = {_pos_key(r.get("planting_position")),
                    _pos_key(r.get("resolution_position"))}
            if keys & scope_keys:
                active.append(r)
        else:
            active.append(r)
    if not scope_keys and active:
        notes.append("当前段没有卷映射：未收回伏笔按全书未收回处理（范围可能偏大）。")
    chosen = {r.get("id"): r for r in active}
    for r in records:
        if isinstance(r, dict) and r.get("id") in overdue_ids:
            chosen[r.get("id")] = r
    out = []
    for r in records:                                       # 保持账本顺序
        if not isinstance(r, dict) or r.get("id") not in chosen:
            continue
        title = str(r.get("title") or "").strip()
        content = str(r.get("content") or "").strip()
        if title or content:
            out.append({"id": r.get("id"), "title": title, "content": content})
    return out, notes


def _preceding(root: str | Path, n: int, enabled: bool = True) -> Optional[Dict[str, Any]]:
    if not enabled or n <= 1:
        return None
    cur = ea.current_chapter(root, n - 1)
    if not cur:
        return None
    text = str(cur.get("text") or "")
    if not text.strip():
        return None
    return {"text": text}


# ---------------------------------------------------------------- 装配 + 白名单
def _put_filtered(source: Dict[str, Any], section: str,
                  fields: Tuple[str, ...], item_id: Any,
                  rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for f in fields:
        v = source.get(f)
        if _has_value(v):
            out[f] = v
            rows.append({"section": section, "field": f,
                         "item_id": item_id, "chars": _chars(v)})
    return out


def _render_block(result: Dict[str, Any]) -> str:
    ctx = result.get("context") or {}
    scope = result.get("scope") or {}
    lines: List[str] = []
    planning = ctx.get("planning") or {}
    if any(planning.get(k) for k in ("volume", "part", "scene")):
        lines.append("## 当前段规划卡")
        for lv in ("volume", "part", "scene"):
            card = planning.get(lv)
            if not card:
                continue
            lines.append("### %s %s" % (_LEVEL_LABELS[lv], scope.get(lv) or ""))
            for f in lc.PLANNING_FIELDS[lv]:
                if f not in card:
                    continue
                v = card[f]
                if f == "key_turning_points":
                    lines.append("- 关键转折点：")
                    for i, pt in enumerate(v, 1):
                        lines.append("  %d. %s" % (i, pt))
                else:
                    lines.append("- %s：%s" % (_FIELD_LABELS.get(f, f), v))
    entities = ctx.get("entities") or []
    if entities:
        lines.append("## 参与本段的实体")
        for ent in entities:
            prof = ent.get("profile") or {}
            name = prof.get("name") or "未命名实体"
            typ = prof.get("type") or ""
            lines.append("### %s%s" % (name, "（%s）" % typ if typ else ""))
            for f in ENTITY_PROFILE_FIELDS:
                if f in ("name", "type") or f not in prof:
                    continue
                v = prof[f]
                if isinstance(v, (list, tuple)):
                    lines.append("- %s：%s" % (_FIELD_LABELS.get(f, f), "、".join(map(str, v))))
                else:
                    lines.append("- %s：%s" % (_FIELD_LABELS.get(f, f), v))
            vs = ent.get("volume_state") or {}
            if vs:
                lines.append("#### 第 %s 卷状态" % (scope.get("volume") or ""))
                for f in lc.STATE_CARD_FIELDS:
                    if f in vs:
                        v = vs[f]
                        if f == "arc_progress":
                            v = "%s%%" % v
                        lines.append("- %s：%s" % (_FIELD_LABELS.get(f, f), v))
    facts = ctx.get("facts") or []
    if facts:
        lines.append("## 本段位置之前的事实（仅参与实体）")
        for f in facts:
            bits = ["第%s章" % f.get("chapter"), str(f.get("kind") or "")]
            if f.get("subject"):
                bits.append(str(f["subject"]))
            if f.get("item"):
                bits.append("（%s）" % f["item"])
            head = " ".join(x for x in bits if x).strip()
            if f.get("detail"):
                lines.append("- %s：%s" % (head, f["detail"]))
            else:
                lines.append("- " + head)
    rules = ctx.get("world_rules") or []
    if rules:
        lines.append("## 世界规则卡（已确认）")
        for r in rules:
            lines.append("### %s（%s）" % (r.get("name") or "", r.get("category") or "未分类"))
            lines.append("- 规则：%s" % (r.get("statement") or ""))
            if r.get("scope_type") == "entities":
                lines.append("- 适用范围：仅限 %s"
                             % ("、".join(str(x) for x in (r.get("scope_entity_ids") or []))
                                or "（未列对象）"))
            else:
                lines.append("- 适用范围：全局")
            if r.get("enforcement"):
                lines.append("- 强制方式：%s" % r["enforcement"])
            for i, ex in enumerate(r.get("exceptions") or [], 1):
                lines.append("- 例外 %d：条件：%s；效果：%s"
                             % (i, ex.get("condition") or "", ex.get("effect") or ""))
            lines.append("- 优先级：%s" % r.get("rule_order"))
    fores = ctx.get("foreshadows") or []
    if fores:
        lines.append("## 当前卷未收回的伏笔")
        for f in fores:
            lines.append("- %s：%s" % (f.get("title") or "", f.get("content") or ""))
    preceding = ctx.get("preceding")
    if preceding and preceding.get("text"):
        lines.append("## 上一章正文（preceding）")
        lines.append(str(preceding["text"]))
    return "\n".join(lines)


def build_context(root: str | Path = ".", chapter: Any = None, *,
                  volume: Any = None, part: Any = None, scene: Any = None,
                  participants: Any = None, include_preceding: bool = True,
                  include_profiles: bool = True) -> Dict[str, Any]:
    """按白名单组装一个章段的写作上下文 + 实际送出清单。只读、零模型。

    `include_profiles=False`（2026-12-23 接线）：不输出实体档案字段，只输出
    参与实体的分卷状态卡（没有状态卡的实体整个不出现）；状态卡标题需要的
    `name` / `type` 仍记在 `entity.profile` 清单行里，清单与块保持一一对应。
    """
    n = _parse_chapter(chapter)
    rootp = Path(root)
    cards = lc.load_cards(rootp)
    scope_entry = (cards.get("chapter_scopes") or {}).get(str(n)) or {}
    scope = {
        "volume": _scope_str(volume) or _scope_str(scope_entry.get("volume")),
        "part": _scope_str(part) or _scope_str(scope_entry.get("part")),
        "scene": _scope_str(scene) or _scope_str(scope_entry.get("scene")),
    }
    notes: List[str] = []

    reg_full = er.load_registry(rootp, include_raw=True)
    reg_by_id = {e["id"]: e for e in reg_full.get("entities") or []}
    raw_by_id = reg_full.get("raw_by_id") or {}
    if not reg_full.get("exists"):
        notes.append("读不到实体编号/设定集：参与实体资料为空。")

    if participants is not None:
        plist = _normalize_participants(reg_by_id, participants)
    elif "participants" in scope_entry:
        plist = _normalize_participants(reg_by_id, scope_entry.get("participants"))
    else:
        plist = _infer_participants(rootp, n, reg_by_id)
        if not plist:
            notes.append("没有指定参与实体，也没有从本章大纲匹配到实体名。")

    rows: List[Dict[str, Any]] = []
    planning_ctx: Dict[str, Any] = {"volume": None, "part": None, "scene": None}
    planning = cards.get("planning") or {}
    for lv in ("volume", "part", "scene"):
        key = scope.get(lv)
        if not key:
            continue
        card = (planning.get(lv) or {}).get(key)
        if not isinstance(card, dict):
            continue
        # 防止范围冲突：篇/场景卡的父级必须对得上当前 scope。
        if lv == "part" and scope.get("volume") and card.get("volume") \
                and card.get("volume") != scope["volume"]:
            notes.append("篇卡 %s 不属于当前卷 %s，已跳过" % (key, scope["volume"]))
            continue
        if lv == "scene":
            if scope.get("volume") and card.get("volume") and card["volume"] != scope["volume"]:
                notes.append("场景卡 %s 不属于当前卷 %s，已跳过" % (key, scope["volume"]))
                continue
            if scope.get("part") and card.get("part") and card["part"] != scope["part"]:
                notes.append("场景卡 %s 不属于当前篇 %s，已跳过" % (key, scope["part"]))
                continue
        content = _put_filtered(card, "planning.%s" % lv,
                                tuple(lc.PLANNING_FIELDS[lv]), key, rows)
        if content:
            planning_ctx[lv] = content
    if not any(planning_ctx.values()):
        notes.append("没有当前段的卷/篇/场景规划卡。")

    entities_ctx: List[Dict[str, Any]] = []
    vol_states = ((cards.get("entity_states") or {}).get("volume") or {})
    vol_map = vol_states.get(scope.get("volume") or "") if scope.get("volume") else None
    for pid in plist:
        ent = reg_by_id.get(pid)
        if not ent:
            continue
        raw = raw_by_id.get(pid)
        profile = _profile_from_entry(ent, raw)
        card = vol_map.get(pid) if isinstance(vol_map, dict) else None
        if include_profiles:
            p_ctx = _put_filtered(profile, "entity.profile",
                                  ENTITY_PROFILE_FIELDS, pid, rows)
            ent_ctx: Dict[str, Any] = {"profile": p_ctx}
            if isinstance(card, dict):
                vs = _put_filtered(card, "entity.volume_state",
                                   tuple(lc.STATE_CARD_FIELDS), pid, rows)
                if vs:
                    ent_ctx["volume_state"] = vs
            entities_ctx.append(ent_ctx)
        else:
            vs = (_put_filtered(card, "entity.volume_state",
                                tuple(lc.STATE_CARD_FIELDS), pid, rows)
                  if isinstance(card, dict) else {})
            if vs:
                # 只带状态卡时，块里仍需要实体名/类别作标题；它们是白名单字段，
                # 一并记进清单，避免“实际送了但清单没有”。
                p_ctx = _put_filtered(profile, "entity.profile",
                                      ("name", "type"), pid, rows)
                entities_ctx.append({"profile": p_ctx, "volume_state": vs})

    facts = _facts_for(rootp, n, plist, reg_by_id)
    for i, f in enumerate(facts):
        fact = _put_filtered(f, "entity.facts", FACT_FIELDS, "fact:%d" % i, rows)
        if fact:
            facts[i] = fact
    # 空字段已由 _put_filtered 过滤；facts 里不可能有空壳
    context: Dict[str, Any] = {
        "planning": planning_ctx,
        "entities": entities_ctx,
        "facts": facts,
        "world_rules": [],
        "foreshadows": [],
        "preceding": _preceding(rootp, n, include_preceding),
    }
    try:
        confirmed_rules = wrc.confirmed_cards(rootp)
        pending = wrc.pending_count(rootp)
    except wrc.RuleCardError as e:
        confirmed_rules, pending = [], 0
        notes.append("世界规则卡读不出来（%s）；未纳入上下文。" % str(e)[:120])
    for rr in confirmed_rules:
        rc = _put_filtered(rr, "world_rules", tuple(wrc.CARD_FIELDS), rr.get("id"), rows)
        if rc:
            context["world_rules"].append(rc)
    if pending:
        notes.append("有 %d 条世界规则草稿待作者确认（未进入上下文）。" % pending)
    fores, fn = _collect_foreshadows(rootp, cards, scope)
    notes.extend(fn)
    for f in fores:
        fs = _put_filtered(f, "foreshadow", ("title", "content"), f.get("id"), rows)
        if fs:
            context["foreshadows"].append(fs)
    if context["preceding"]:
        _put_filtered(context["preceding"], "preceding", ("text",),
                      "ch%02d" % (n - 1), rows)
    else:
        notes.append("没有上一章正文（preceding）。")

    violations = []
    for row in rows:
        allowed = WHITELIST.get(row["section"], ())
        if row["field"] not in allowed:
            violations.append(row)
    if violations:
        raise ContextError("内部白名单校验失败：%s"
                           % [(v.get("section"), v.get("field")) for v in violations[:5]])

    result = {
        "chapter": n,
        "scope": scope,
        "participants": plist,
        "context": context,
        "notes": notes,
    }
    result["block"] = _render_block(result)
    result["manifest"] = {
        "chapter": n,
        "scope": scope,
        "participants": plist,
        "options": {
            "include_profiles": bool(include_profiles),
            "include_preceding": bool(include_preceding),
        },
        "whitelist": {k: list(v) for k, v in WHITELIST.items()},
        "fields": rows,
        "violations": violations,
        "note": ("fields 是实际送入模型的白名单字段；item_id 只作清单定位、不进 block；"
                 "说明性标题与空行不是字段。"),
    }
    return result


def render_block(result: Dict[str, Any]) -> str:
    """把 build_context() 的结果渲染成白名单文本（公开别名）。"""
    return _render_block(result)
