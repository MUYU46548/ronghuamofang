# -*- coding: utf-8 -*-
"""写作上下文白名单组装（2026-12-22，12-13 报告卡 5）。

## 白名单（只送这些字段；内部字段一律不送）

- 当前段的规划卡（卷 / 篇 / 场景）：`premise`、`major_conflict`、
  `key_turning_points`、`start_state`、`end_state`，篇/场景另有 `continuity_notes`；
- 参与本段的实体资料：白名单化的实体档案（见 `ENTITY_PROFILE_FIELDS`）+
  该实体在**当前卷**的分卷状态卡，只取状态卡字段；调用方已有实体档案块时
  可传 `include_profiles=False`，只带分卷状态卡（实体名/类别仍随状态卡输出并记入清单）；
- 大纲“涉及角色”一跳链接带出的关联条目（`entity.related`，档案同白名单字段）+
  大纲直接点名/一跳关联的地点、势力、世界规则、物品（2026-12-23 整段切换补齐）；
- 这些参与实体在**本章之前**的事实（来自 `story_state` 的死亡 / 失去物品 / 持有物品，
  按实体名筛选；`unknown_name` / `act` / `time` 不进）；
- 本章相关时间线（`year` / `event` / `locked`）与情节碎片（`summary` / `status`，
  含未启用候选素材）—— 2026-12-23 整段切换补齐；
- 之前章节的章后记录（2026-12-23 接入）：只取作者确认、未作废、未待复核的记录；
  上一章总是带上，更早的按参与实体相关过滤；事件取 `chapter/title/content`，
  章报告取 `chapter/summary/issues`（同章取最高版本），状态变化取
  `chapter/kind/subject/object/from/to`（实体编号换成名字，不送内部编号/证据锚点）；
- 当前卷未收回的伏笔 + 所有超期伏笔，只取 `title` / `content`；
- 世界规则：已确认规则卡优先；没有确认卡时回落旧规则源
  （`world_rules_legacy`，只取 `name` / `statement` / `forbidden` / `prefer` / `severity`）；
- 真实的 preceding 正文：上一章当前最高层正文（整段原文，不是摘要）。

**不送**：实体/卡片的 `id`、`volume`/`part`、`entity_id`、`kind`（内部类型）、
`source`、`path`、`updated_at`、`anchor`、统计/审计字段、`chapter_scopes`。
`locked` 作为**语义标记**进白名单（2026-12-23 整段切换：锁定语义不变），
只在条目确实 locked 时出现，渲染为“locked，不可违逆”。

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
- 本模块是写作上下文的**唯一组装器**（2026-12-23 起 stage4 整段切换，
  见 `stage4_writing._writing_context` / `render_parts`）；当前段的卷/篇/场景可在
  `layered_cards.chapter_scopes` 里显式指定，或由调用参数传入。
  `include_profiles=False` / `include_preceding=False` 仍保留给其他调用方按需裁剪。
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from utils import chapter_records as cr
from utils import context_match as cm
from utils import entity_registry as er
from utils import evidence_anchor as ea
from utils import foreshadow_ledger as fl
from utils import layered_cards as lc
from utils import story_state as ss
from utils import world_rule_cards as wrc
from utils import world_rules as wr
from utils.file_io import read_text
from utils.setting_schema import FULL_TEXT_CAP, normalize_character, normalize_period

ENTITY_PROFILE_FIELDS = (
    "name", "type", "role", "traits", "abilities", "relations",
    "summary", "body", "locked", "period", "phases",
)
FACT_FIELDS = ("chapter", "kind", "subject", "item", "detail")
CHAPTER_RECORD_EVENT_FIELDS = ("chapter", "title", "content")
CHAPTER_RECORD_REPORT_FIELDS = ("chapter", "summary", "issues")
CHAPTER_RECORD_STATE_FIELDS = ("chapter", "kind", "subject", "object", "from", "to")
TIMELINE_FIELDS = ("year", "event", "locked")
PLOT_FRAGMENT_FIELDS = ("summary", "status")
LEGACY_RULE_FIELDS = ("name", "statement", "forbidden", "prefer", "severity")
_FACT_KIND_LABEL = {"death": "死亡", "lose_item": "失去物品", "hold_item": "持有物品"}
_PARTICIPANT_KINDS = ("character", "location", "faction", "item", "concept")
_INFER_KINDS = ("character", "location", "faction", "item")

#: 唯一白名单表。manifest/渲染都从这里校验/读取；顺序也就是渲染顺序。
WHITELIST: Dict[str, Tuple[str, ...]] = {
    "planning.volume": tuple(lc.PLANNING_FIELDS["volume"]),
    "planning.part": tuple(lc.PLANNING_FIELDS["part"]),
    "planning.scene": tuple(lc.PLANNING_FIELDS["scene"]),
    "entity.profile": ENTITY_PROFILE_FIELDS,
    "entity.related": ENTITY_PROFILE_FIELDS,
    "entity.volume_state": tuple(lc.STATE_CARD_FIELDS),
    "entity.facts": FACT_FIELDS,
    "chapter_record.event": CHAPTER_RECORD_EVENT_FIELDS,
    "chapter_record.report": CHAPTER_RECORD_REPORT_FIELDS,
    "chapter_record.state_change": CHAPTER_RECORD_STATE_FIELDS,
    "foreshadow": ("title", "content"),
    "world_rules": tuple(wrc.CARD_FIELDS),
    "world_rules_legacy": LEGACY_RULE_FIELDS,
    "world.timeline": TIMELINE_FIELDS,
    "plot_fragment": PLOT_FRAGMENT_FIELDS,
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
    "body": "原文",
    "locked": "锁定",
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
    "title": "标题",
    "content": "内容",
    "issues": "遗留问题",
    "subject": "对象",
    "object": "相关对象",
    "from": "原状态",
    "to": "新状态",
    "year": "年份",
    "event": "事件",
    "statement": "规则",
    "forbidden": "不许出现",
    "prefer": "该说",
    "severity": "级别",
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


def _phase_lines(entry: Any, outline_text: str = "") -> Tuple[str, List[str]]:
    """时期标签 + 演变分期（与 setting_schema.period_lines 同一口径）。

    `outline_text` 用于给大纲点到的时期打“← 本章”标记；大纲没提到时期时
    明确写“按与本章描写相符的那一期写”，不替作者猜。
    """
    if not isinstance(entry, dict):
        return "", []
    p = normalize_period(entry)
    label = str(p.get("label") or "").strip()
    lines = []
    hit = False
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
            if era and outline_text and era in outline_text:
                text += "　← 本章大纲提到这个时期，按这一版写"
                hit = True
            lines.append(text.strip())
    if lines and outline_text and not hit:
        lines.append("（本章大纲没写具体时期 —— 按与本章描写相符的那一期写；"
                     "确实判不出来时取最早出现的那一期，并且别把状态写成永恒不变）")
    return label, lines


def _summary_from(raw: Dict[str, Any]) -> str:
    for k in ("description", "desc", "summary", "snippet", "简介", "说明", "描述",
              "内容"):
        v = raw.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip()
    return ""


def _cap_body(text: str) -> str:
    """原文上限（与 setting_schema.FULL_TEXT_CAP 同口径）；截断必须写明没进多少。"""
    if len(text) > FULL_TEXT_CAP:
        return (text[:FULL_TEXT_CAP]
                + "\n…（原文共 %d 字，只注入了前 %d 字，余 %d 字未注入）"
                % (len(text), FULL_TEXT_CAP, len(text) - FULL_TEXT_CAP))
    return text


def _cap_summary(text: str, cap: int) -> str:
    """摘要上限（角色 200 / 其他条目 300，与旧上下文块同口径）。"""
    if len(text) > cap:
        return text[:cap] + "…（共 %d 字，余 %d 字未注入）" % (len(text), len(text) - cap)
    return text


def _profile_from_entry(ent: Dict[str, Any], raw: Any,
                        outline_text: str = "") -> Dict[str, Any]:
    """把设定集原始条目压成实体档案白名单。

    2026-12-23 整段切换补齐：`body`（原文全文，优先于简介）、`locked`（语义标记，
    只在确实 locked 时出现）与时期演变提示；内部 id/source/path 仍不取。
    """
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
        body = str(raw.get("body") or "").strip()
        if body:
            prof["body"] = _cap_body(body)
        elif str(nc.get("snippet") or "").strip():
            prof["summary"] = _cap_summary(str(nc["snippet"]).strip(), 200)
        if nc.get("locked"):
            prof["locked"] = True
        label, phases = _phase_lines(raw, outline_text)
    else:
        summary = ""
        body = ""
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
            body = str(raw.get("body") or "").strip()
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
            if raw.get("locked"):
                prof["locked"] = True
            label, phases = _phase_lines(raw, outline_text)
        if body:
            prof["body"] = _cap_body(body)
        elif summary:
            prof["summary"] = _cap_summary(summary, 300)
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


def _load_setting(sp: Path) -> Tuple[Dict[str, Any], List[str]]:
    """只读设定集（时间线 / 情节碎片 / 世界条目的筛选来源）。读不出来只记 note。"""
    if not sp.is_file():
        return {}, []
    try:
        data = json.loads(read_text(sp))
        if not isinstance(data, dict):
            raise ValueError("顶层不是对象")
        return data, []
    except (OSError, ValueError, UnicodeError) as e:
        return {}, ["设定集读不出来（%s）；地点/势力/时间线/情节碎片未纳入上下文。"
                    % str(e)[:120]]


def _eid_for_character(registry: Dict[str, Dict[str, Any]],
                       nc: Dict[str, Any]) -> str:
    name = str(nc.get("name") or "").strip()
    for eid, ent in registry.items():
        if ent.get("kind") == "character" and ent.get("name") == name:
            return eid
    rid = str(nc.get("id") or "").strip()
    if rid and ("character:%s" % rid) in registry:
        return "character:%s" % rid
    return ""


def _eid_for_world(registry: Dict[str, Dict[str, Any]],
                   kind: Optional[str], name: str) -> str:
    for eid, ent in registry.items():
        if ent.get("name") != name:
            continue
        if kind and ent.get("kind") == kind:
            return eid
        if not kind and ent.get("kind") not in ("character", "rule"):
            return eid
    if kind:
        for eid, ent in registry.items():
            if ent.get("name") == name and ent.get("kind") != "character":
                return eid
    return ""


def _world_entry_names(setting: Dict[str, Any]) -> List[Tuple[Optional[str], str]]:
    """旧上下文块筛过的四类世界条目（地点 / 势力 / 世界规则 / 物品）。"""
    out: List[Tuple[Optional[str], str]] = []
    world = setting.get("world") or {}
    if isinstance(world, dict):
        for bucket, kind in (("locations", "location"), ("factions", "faction"),
                             ("magic_system", "concept"), ("items", "item")):
            items = world.get(bucket) or []
            if isinstance(items, dict):
                items = [items]
            if not isinstance(items, list):
                continue
            for it in items:
                if isinstance(it, dict):
                    nm = str(it.get("name") or "").strip()
                    if nm:
                        out.append((kind, nm))
    elif isinstance(world, list):
        for it in world:
            if isinstance(it, dict):
                nm = str(it.get("name") or "").strip()
                if nm:
                    out.append((None, nm))
    return out


def _extra_entries(setting: Dict[str, Any], registry: Dict[str, Dict[str, Any]],
                   involved: List[str], related_names: List[str],
                   plist: List[str], outline_text: str) -> List[Tuple[str, bool]]:
    """大纲直接点名或一跳关联、但不在参与实体里的条目（旧块曾注入的那批）。

    返回 [(eid, related)]；`related=True` 表示“大纲没直接点名、由链接带出，未必出场”。
    参与实体不重复出现在这里。
    """
    out: List[Tuple[str, bool]] = []
    seen = set(plist)

    def add(eid: str, related: bool) -> None:
        if eid and eid not in seen:
            seen.add(eid)
            out.append((eid, bool(related)))

    related_set = {str(x).strip() for x in (related_names or []) if str(x).strip()}
    for raw in setting.get("characters") or []:
        if not isinstance(raw, dict):
            continue
        nc = normalize_character(raw)
        if not nc:
            continue
        eid = _eid_for_character(registry, nc)
        if not eid:
            continue
        if cm.name_matches(nc, involved):
            add(eid, False)
        elif related_set and cm.name_matches(nc, related_names):
            add(eid, True)

    for kind, name in _world_entry_names(setting):
        if name in outline_text:
            add(_eid_for_world(registry, kind, name), False)
        elif name in related_set:
            add(_eid_for_world(registry, kind, name), True)
    return out


def _timeline_entries(setting: Dict[str, Any], hit_names: set) -> List[Dict[str, Any]]:
    """本章相关时间线（命中涉及角色/参与实体名的条目；保留 locked 语义）。"""
    if not hit_names:
        return []
    out: List[Dict[str, Any]] = []
    for ev in setting.get("timeline") or []:
        if not isinstance(ev, dict):
            continue
        event = str(ev.get("event") or "")
        if not any(nm and nm in event for nm in hit_names):
            continue
        body = event if len(event) <= 300 else event[:300] + "…"
        rec: Dict[str, Any] = {}
        if _has_value(ev.get("year")):
            rec["year"] = ev.get("year")
        if body:
            rec["event"] = body
        if ev.get("locked"):
            rec["locked"] = True
        if rec:
            out.append(rec)
    return out


def _plot_fragment_entries(setting: Dict[str, Any],
                           hit_names: set) -> List[Dict[str, Any]]:
    """情节碎片：命中参与实体的条目 + 未启用候选（最多 3 条，旧块同口径）。"""
    out: List[Dict[str, Any]] = []
    unused_left = 3
    for pf in setting.get("plot_fragments") or []:
        if not isinstance(pf, dict):
            continue
        summary = str(pf.get("summary") or "").strip()
        if not summary:
            continue
        status = str(pf.get("status") or "").strip()
        hit = bool(hit_names) and any(nm and nm in summary for nm in hit_names)
        if hit:
            tag = status
        elif status == "unused" and unused_left > 0:
            unused_left -= 1
            tag = "未启用，可作候选素材"
        else:
            continue
        body = summary if len(summary) <= 300 else summary[:300] + "…"
        rec: Dict[str, Any] = {"summary": body}
        if tag:
            rec["status"] = tag
        out.append(rec)
    return out


def _legacy_rules(rootp: Path) -> Tuple[List[Dict[str, Any]], List[str]]:
    """没有已确认规则卡时的回落：旧规则源（config/world_rules.yaml + setting world.rules）。"""
    try:
        loaded = wr.load_rules(rootp)
    except Exception as e:                                   # noqa: BLE001
        return [], ["旧规则源读不出来（%s）；本次没有可用的世界规则。" % str(e)[:120]]
    notes: List[str] = []
    if loaded.get("error"):
        notes.append("旧规则源读取有问题：%s" % str(loaded["error"])[:160])
    out: List[Dict[str, Any]] = []
    for r in loaded.get("rules") or []:
        if not isinstance(r, dict):
            continue
        rec = {k: r.get(k) for k in LEGACY_RULE_FIELDS if _has_value(r.get(k))}
        if rec:
            out.append(rec)
    return out, notes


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


_CHARACTER_TYPE = er.KIND_LABELS.get("character", "角色")


def _entity_heading(prof: Dict[str, Any], related: bool = False) -> str:
    name = prof.get("name") or "未命名实体"
    typ = prof.get("type") or ""
    head = "### %s%s" % (name, "（%s）" % typ if typ else "")
    if prof.get("locked"):
        head += "（locked 条目，绝对不可违逆）"
    if related:
        head += "（关联项，未必在本章出场）"
    return head


def _render_profile_fields(prof: Dict[str, Any], lines: List[str]) -> None:
    """档案字段渲染：原文优先于简介；时期演变保留“只写本章这一版”的提示。"""
    for f in ENTITY_PROFILE_FIELDS:
        if f in ("name", "type", "locked", "period", "phases") or f not in prof:
            continue
        v = prof[f]
        if f == "body":
            lines.append("- %s（写作时以它为准）：" % _FIELD_LABELS.get(f, f))
            lines.append(str(v))
        elif isinstance(v, (list, tuple)):
            lines.append("- %s：%s" % (_FIELD_LABELS.get(f, f), "、".join(map(str, v))))
        else:
            lines.append("- %s：%s" % (_FIELD_LABELS.get(f, f), v))
    period = prof.get("period") or ""
    phases = prof.get("phases") or []
    if period and not phases:
        lines.append("- 时期：%s（**这条设定只在这一时期成立**，别把别的时期的写法混进来）"
                     % period)
    elif period:
        lines.append("- 所属时期：%s" % period)
    if phases:
        lines.append("- 演变（同一对象在不同时期状态不同 —— **只写本章所处时期的那一版，"
                     "不得把不同时期混用**）：")
        for ph in phases:
            lines.append("  - %s" % ph)


def _render_planning(ctx: Dict[str, Any], scope: Dict[str, str],
                     lines: List[str]) -> None:
    planning = ctx.get("planning") or {}
    if not any(planning.get(k) for k in ("volume", "part", "scene")):
        return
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


def _render_entities(entities: List[Dict[str, Any]], scope: Dict[str, str],
                     lines: List[str]) -> None:
    if not entities:
        return
    lines.append("## 参与本段的实体")
    for ent in entities:
        prof = ent.get("profile") or {}
        lines.append(_entity_heading(prof))
        _render_profile_fields(prof, lines)
        vs = ent.get("volume_state") or {}
        if vs:
            lines.append("#### 第 %s 卷状态" % (scope.get("volume") or ""))
            for f in lc.STATE_CARD_FIELDS:
                if f in vs:
                    v = vs[f]
                    if f == "arc_progress":
                        v = "%s%%" % v
                    lines.append("- %s：%s" % (_FIELD_LABELS.get(f, f), v))


def _render_facts(facts: List[Dict[str, Any]], lines: List[str]) -> None:
    if not facts:
        return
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


def _render_world_rules_cards(rules: List[Dict[str, Any]], lines: List[str]) -> None:
    if not rules:
        return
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


def _render_legacy_rules(rules: List[Dict[str, Any]], lines: List[str]) -> None:
    """旧规则源回落（没有已确认规则卡时）：保留“不许出现 / 该说 / 建议”的措辞。"""
    if not rules:
        return
    lines.append("## 本书世界规则（违反即废稿）")
    for r in rules:
        if r.get("severity") == "warn":
            lines.append("- [建议] %s：%s" % (r.get("name") or "", r.get("statement") or ""))
        else:
            lines.append("- %s：%s" % (r.get("name") or "", r.get("statement") or ""))
        if r.get("forbidden"):
            lines.append("  不许出现：%s" % " / ".join(str(x) for x in r["forbidden"]))
        if r.get("prefer"):
            lines.append("  该说：%s" % " / ".join(str(x) for x in r["prefer"]))
    lines.append("")
    lines.append("写完本章前自己扫一遍：上面“不许出现”的词一个都不能留。")


def render_parts(result: Dict[str, Any]) -> Dict[str, str]:
    """把白名单上下文拆成 stage4 模板的三个槽：角色卡 / 相关设定条目 / 上一章正文。

    所有内容都来自 `result["context"]`（即 manifest 清单里的字段），不另拼旧块。
    """
    ctx = result.get("context") or {}
    scope = result.get("scope") or {}
    c_lines: List[str] = []
    w_lines: List[str] = []
    s_lines: List[str] = []

    entities = ctx.get("entities") or []
    related = ctx.get("related") or []
    rel_chars = [x for x in related
                 if (x.get("profile") or {}).get("type") == _CHARACTER_TYPE]
    rel_others = [x for x in related
                  if (x.get("profile") or {}).get("type") != _CHARACTER_TYPE]

    _render_entities(entities, scope, c_lines)
    _render_entities(entities, scope, s_lines)
    if rel_chars:
        c_lines.append("## 关联角色（大纲未直接点名，未必出场；由链接一跳带出）")
        s_lines.append("## 关联角色（大纲未直接点名，未必出场；由链接一跳带出）")
        for ent in rel_chars:
            prof = ent.get("profile") or {}
            c_lines.append(_entity_heading(prof, related=bool(ent.get("related"))))
            _render_profile_fields(prof, c_lines)
            s_lines.append(_entity_heading(prof, related=bool(ent.get("related"))))
            _render_profile_fields(prof, s_lines)
    _render_facts(ctx.get("facts") or [], c_lines)

    _render_planning(ctx, scope, w_lines)
    if rel_others:
        w_lines.append("## 本章相关设定条目（大纲直接点名或一跳关联）")
        s_lines.append("## 本章相关设定条目（大纲直接点名或一跳关联）")
        for ent in rel_others:
            prof = ent.get("profile") or {}
            w_lines.append(_entity_heading(prof, related=bool(ent.get("related"))))
            _render_profile_fields(prof, w_lines)
            s_lines.append(_entity_heading(prof, related=bool(ent.get("related"))))
            _render_profile_fields(prof, s_lines)
    timeline = ctx.get("timeline") or []
    if timeline:
        w_lines.append("## 本章相关时间线")
        s_lines.append("## 本章相关时间线")
        for ev in timeline:
            year = ev.get("year")
            line = "- %s%s" % (((("[%s] " % year) if year not in (None, "") else "")),
                               ev.get("event") or "")
            if ev.get("locked"):
                line += "（locked）"
            w_lines.append(line)
            s_lines.append(line)
    fragments = ctx.get("plot_fragments") or []
    if fragments:
        w_lines.append("## 情节碎片")
        s_lines.append("## 情节碎片")
        for pf in fragments:
            tag = pf.get("status")
            line = "- %s%s" % (pf.get("summary") or "",
                               ("（%s）" % tag) if tag else "")
            w_lines.append(line)
            s_lines.append(line)
    _render_world_rules_cards(ctx.get("world_rules") or [], w_lines)
    _render_legacy_rules(ctx.get("world_rules_legacy") or [], w_lines)
    fores = ctx.get("foreshadows") or []
    if fores:
        w_lines.append("## 当前卷未收回的伏笔")
        for f in fores:
            w_lines.append("- %s：%s" % (f.get("title") or "", f.get("content") or ""))
    _render_chapter_records(ctx, w_lines)

    p_lines: List[str] = []
    preceding = ctx.get("preceding")
    if preceding and preceding.get("text"):
        p_lines.append("## 上一章正文（preceding）")
        p_lines.append(str(preceding["text"]))
    return {
        "characters": "\n".join(c_lines),
        "world": "\n".join(w_lines),
        "preceding": "\n".join(p_lines),
        "setting": "\n".join(s_lines),
    }


def _render_chapter_records(ctx: Dict[str, Any], lines: List[str]) -> None:
    """之前章节的章后记录：只渲染白名单字段；作者确认过，写作时守住。"""
    rec = ctx.get("chapter_records") or {}
    events = rec.get("events") or []
    reports = rec.get("reports") or []
    changes = rec.get("state_changes") or []
    if not (events or reports or changes):
        return
    lines.append("## 之前章节的章后记录（作者已确认，写本章时守住）")
    if events:
        lines.append("### 事件")
        for ev in events:
            lines.append("- 第 %s 章 · %s：%s" % (
                ev.get("chapter"), ev.get("title") or "", ev.get("content") or ""))
    if reports:
        lines.append("### 章报告")
        for rep in reports:
            lines.append("- 第 %s 章：%s" % (rep.get("chapter"), rep.get("summary") or ""))
            if rep.get("issues"):
                lines.append("  遗留问题：" + "；".join(str(x) for x in rep["issues"]))
    if changes:
        lines.append("### 状态变化")
        for sc in changes:
            who = sc.get("subject") or ""
            if sc.get("object"):
                who = "%s ↔ %s" % (who, sc.get("object"))
            lines.append("- 第 %s 章 · %s · %s：%s → %s" % (
                sc.get("chapter"), sc.get("kind") or "", who,
                sc.get("from") or "无主", sc.get("to") or "无主"))


def _resolve_record_name(pid: Any, reg_by_id: Dict[str, Dict[str, Any]]) -> str:
    key = str(pid or "").strip()
    if not key:
        return ""
    ent = reg_by_id.get(key)
    return str(ent.get("name") or "") if ent else ""


def _collect_chapter_records(rootp: Path, n: int, plist: List[str],
                             reg_by_id: Dict[str, Dict[str, Any]]):
    """收集之前章节里与本章参与实体相关的章后记录（只读；坏文件降级成 note）。

    规则：
      - 只看第 1..N-1 章；已作废 / 待复核的记录不进上下文，数量写进 notes；
      - 上一章（N-1）的记录总是带上；更早的章按 related_entities 或状态变化的
        subject/object 是否命中参与实体过滤；没有参与实体时只带上一章；
      - 章报告同一章取版本号最高的干净版本；
      - 三列各留上限（事件 20 / 报告 8 / 状态变化 20），超了取最近的并写 note。
    """
    out = {"events": [], "reports": [], "state_changes": []}
    notes: List[str] = []
    if n <= 1:
        return out, notes
    pset = set(plist)
    prev_ch = n - 1
    skipped_void = 0
    skipped_review = 0
    skipped_unresolved = 0
    events: List[Dict[str, Any]] = []
    reports_by_ch: Dict[int, Dict[str, Any]] = {}
    changes: List[Dict[str, Any]] = []
    try:
        for ch in range(1, n):
            view = cr.get_chapter_records(rootp, ch)
            related_ok = lambda rel: (                       # noqa: E731
                ch == prev_ch or (bool(pset) and (not rel or bool(set(rel) & pset))))
            for ev in view.get("events") or []:
                if ev.get("is_voided"):
                    skipped_void += 1
                    continue
                if ev.get("needs_review"):
                    skipped_review += 1
                    continue
                if not related_ok(ev.get("related_entities") or []):
                    continue
                events.append({"chapter": ch, "title": ev.get("title") or "",
                               "content": ev.get("content") or ""})
            for rep in view.get("reports") or []:
                if rep.get("is_voided"):
                    skipped_void += 1
                    continue
                if rep.get("needs_review"):
                    skipped_review += 1
                    continue
                if not related_ok(rep.get("related_entities") or []):
                    continue
                cur = reports_by_ch.get(ch)
                if cur is None or int(rep.get("report_version") or 0) >= int(cur.get("report_version") or 0):
                    reports_by_ch[ch] = rep
            for sc in view.get("state_changes") or []:
                if sc.get("is_voided"):
                    skipped_void += 1
                    continue
                if sc.get("needs_review"):
                    skipped_review += 1
                    continue
                sub_id = str(sc.get("subject_id") or "")
                obj_id = str(sc.get("object_id") or "")
                if ch != prev_ch:
                    if not pset or not ({sub_id, obj_id} & pset):
                        continue
                sub_name = _resolve_record_name(sub_id, reg_by_id)
                obj_name = _resolve_record_name(obj_id, reg_by_id) if obj_id else ""
                if not sub_name or (obj_id and not obj_name):
                    skipped_unresolved += 1
                    continue
                kind = str(sc.get("kind") or "")
                fv = str(sc.get("from") or "").strip()
                tv = str(sc.get("to") or "").strip()
                if kind == "ownership":
                    f_name = _resolve_record_name(fv, reg_by_id) if fv else "无主"
                    t_name = _resolve_record_name(tv, reg_by_id) if tv else "无主"
                    if (fv and not _resolve_record_name(fv, reg_by_id)) or \
                            (tv and not _resolve_record_name(tv, reg_by_id)):
                        skipped_unresolved += 1
                        continue
                else:
                    f_name, t_name = fv, tv
                item = {"chapter": ch,
                        "kind": cr.STATE_KIND_LABELS.get(kind, kind),
                        "subject": sub_name, "from": f_name, "to": t_name}
                if obj_name:
                    item["object"] = obj_name
                changes.append(item)
    except cr.RecordError as e:
        notes.append("章后记录读不出来（%s）；未纳入上下文。" % str(e)[:120])
        return out, notes

    if skipped_void or skipped_review:
        parts = []
        if skipped_void:
            parts.append("%d 条已作废" % skipped_void)
        if skipped_review:
            parts.append("%d 条待复核" % skipped_review)
        notes.append("章后记录里有 " + "、".join(parts) + "，未进入上下文。")
    if skipped_unresolved:
        notes.append("章后记录里有 %d 条引用的实体/归属查不到名字，未进入上下文。" % skipped_unresolved)

    events.sort(key=lambda x: x.get("chapter") or 0)
    if len(events) > 20:
        notes.append("章后记录事件较多（%d 条），只取最近 20 条进入上下文。" % len(events))
        events = events[-20:]
    reps = [reports_by_ch[k] for k in sorted(reports_by_ch)]
    if len(reps) > 8:
        notes.append("章后记录章报告较多（%d 章），只取最近 8 章进入上下文。" % len(reps))
        reps = reps[-8:]
    changes.sort(key=lambda x: x.get("chapter") or 0)
    if len(changes) > 20:
        notes.append("章后记录状态变化较多（%d 条），只取最近 20 条进入上下文。" % len(changes))
        changes = changes[-20:]

    out["events"] = events
    out["reports"] = [{"chapter": int(rep.get("chapter") or 0),
                       "summary": rep.get("summary") or "",
                       "issues": [str(x) for x in (rep.get("issues") or [])]}
                      for rep in reps]
    out["state_changes"] = changes
    return out, notes


def _render_block(result: Dict[str, Any]) -> str:
    parts = render_parts(result)
    return "\n\n".join(p for p in (parts.get("characters") or "",
                                   parts.get("world") or "",
                                   parts.get("preceding") or "") if p)


def build_context(root: str | Path = ".", chapter: Any = None, *,
                  volume: Any = None, part: Any = None, scene: Any = None,
                  participants: Any = None, include_preceding: bool = True,
                  include_profiles: bool = True,
                  setting_path: Any = None) -> Dict[str, Any]:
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

    setting_sp = (Path(setting_path) if setting_path not in (None, "")
                  else rootp / "data" / "setting" / "setting.json")
    if not setting_sp.is_absolute():
        setting_sp = rootp / setting_sp
    reg_full = er.load_registry(rootp, include_raw=True,
                                setting_rel=str(setting_sp))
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

    outline_text = _read_outline(rootp, n)
    setting, setting_notes = _load_setting(setting_sp)
    notes.extend(setting_notes)
    involved = cm.involved_names(outline_text)
    part_names = [str((reg_by_id.get(pid) or {}).get("name") or "").strip()
                  for pid in plist]
    seeds = [x for x in involved + part_names if x]
    related_names = cm.expand_links(setting, seeds) if setting else []
    hit_names = {x for x in (involved + part_names) if x}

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
        profile = _profile_from_entry(ent, raw, outline_text)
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

    related_ctx: List[Dict[str, Any]] = []
    if include_profiles:
        for eid, is_related in _extra_entries(setting, reg_by_id, involved,
                                              related_names, plist, outline_text):
            ent = reg_by_id.get(eid)
            if not ent:
                continue
            prof = _profile_from_entry(ent, raw_by_id.get(eid), outline_text)
            p_ctx = _put_filtered(prof, "entity.related",
                                  ENTITY_PROFILE_FIELDS, eid, rows)
            if p_ctx:
                related_ctx.append({"profile": p_ctx,
                                    "related": bool(is_related)})

    facts = _facts_for(rootp, n, plist, reg_by_id)
    for i, f in enumerate(facts):
        fact = _put_filtered(f, "entity.facts", FACT_FIELDS, "fact:%d" % i, rows)
        if fact:
            facts[i] = fact
    # 空字段已由 _put_filtered 过滤；facts 里不可能有空壳
    context: Dict[str, Any] = {
        "planning": planning_ctx,
        "entities": entities_ctx,
        "related": related_ctx,
        "facts": facts,
        "world_rules": [],
        "world_rules_legacy": [],
        "timeline": [],
        "plot_fragments": [],
        "foreshadows": [],
        "chapter_records": {"events": [], "reports": [], "state_changes": []},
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
    if not confirmed_rules:
        legacy_rules, legacy_notes = _legacy_rules(rootp)
        notes.extend(legacy_notes)
        for i, lr in enumerate(legacy_rules, 1):
            rec = _put_filtered(lr, "world_rules_legacy", LEGACY_RULE_FIELDS,
                                "legacy:%d" % i, rows)
            if rec:
                context["world_rules_legacy"].append(rec)
    if pending:
        notes.append("有 %d 条世界规则草稿待作者确认（未进入上下文）。" % pending)
    for i, ev in enumerate(_timeline_entries(setting, hit_names), 1):
        rec = _put_filtered(ev, "world.timeline", TIMELINE_FIELDS,
                            "timeline:%d" % i, rows)
        if rec:
            context["timeline"].append(rec)
    for i, pf in enumerate(_plot_fragment_entries(setting, hit_names), 1):
        rec = _put_filtered(pf, "plot_fragment", PLOT_FRAGMENT_FIELDS,
                            "plot:%d" % i, rows)
        if rec:
            context["plot_fragments"].append(rec)
    fores, fn = _collect_foreshadows(rootp, cards, scope)
    notes.extend(fn)
    for f in fores:
        fs = _put_filtered(f, "foreshadow", ("title", "content"), f.get("id"), rows)
        if fs:
            context["foreshadows"].append(fs)
    cr_ctx, cr_notes = _collect_chapter_records(rootp, n, plist, reg_by_id)
    notes.extend(cr_notes)
    for i, ev in enumerate(cr_ctx["events"]):
        rec = _put_filtered(ev, "chapter_record.event", CHAPTER_RECORD_EVENT_FIELDS,
                            "crev:%s:%d" % (ev.get("chapter"), i), rows)
        if rec:
            context["chapter_records"]["events"].append(rec)
    for i, rep in enumerate(cr_ctx["reports"]):
        rec = _put_filtered(rep, "chapter_record.report", CHAPTER_RECORD_REPORT_FIELDS,
                            "crrep:%s:%d" % (rep.get("chapter"), i), rows)
        if rec:
            context["chapter_records"]["reports"].append(rec)
    for i, sc in enumerate(cr_ctx["state_changes"]):
        rec = _put_filtered(sc, "chapter_record.state_change", CHAPTER_RECORD_STATE_FIELDS,
                            "crsc:%s:%d" % (sc.get("chapter"), i), rows)
        if rec:
            context["chapter_records"]["state_changes"].append(rec)
    if not any(context["chapter_records"].values()):
        notes.append("之前章节还没有可用的章后记录（不影响写作）。")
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
