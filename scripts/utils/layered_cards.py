# -*- coding: utf-8 -*-
"""分层状态卡（2026-12-22，12-13 报告卡 5 的数据层）。

## 数据

`data/state/layered_cards.json`（独立新文件，不迁移、不改旧数据）：

    {
      "schema": 1,
      "planning": {
        "volume":  {"<卷id>":  {"id","premise","major_conflict",
                                "key_turning_points","start_state","end_state"}},
        "part":    {"<篇id>":  {"...上述字段", "volume","continuity_notes"}},
        "scene":   {"<场景id>": {"...上述字段", "volume","part","continuity_notes"}}
      },
      "entity_states": {
        "volume": {"<卷id>": {"<实体id>": {
            "entity_id","kind","participation_scope","current_goal","start_state",
            "planned_end_state","arc_progress","psychological_state",
            "public_state","hidden_state"}}}
      },
      "chapter_scopes": {
        "<章号>": {"volume":"<卷id>","part":"<篇id>","scene":"<场景id>",
                   "participants":["character:c001", ...]}
      }
    }

字段上限（报告第三节做法 5）：

- 规划卡：`premise` ≤1000、`major_conflict` ≤2000、`key_turning_points` ≤20 条、
  `start_state` / `end_state` ≤2000；`continuity_notes` 仅篇/场景有（无字数上限）。
- 角色/势力分卷状态卡：`current_goal` ≤1000、`start_state` / `planned_end_state` ≤2000、
  `psychological_state` / `public_state` / `hidden_state` ≤1000、
  `arc_progress` 0–100 的整数；`participation_scope` 无字数上限。

结构字段（`id`/`volume`/`part`/`entity_id`/`kind`/`updated_at`）只用于查找与校验，
**不进写作上下文**（白名单在 `utils.writing_context`）。

## 写入口

`save_planning_card()` / `save_entity_state_card()` / `set_chapter_scope()` 都要求
显式 `confirmed=True`（作者确认）；写函数只做字段/层级校验，不调模型、不生成内容、
不碰 `chapter_records` / 正文 / 设定集。未传的字段沿用旧值（新建时留空），
所以可逐字段增量填写。
"""
from __future__ import annotations

import copy
import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from utils import entity_registry as er
from utils.file_io import read_text, write_text

CARDS_REL = "data/state/layered_cards.json"
PLANNING_LEVELS = ("volume", "part", "scene")
_LEVEL_ALIASES = {
    "volume": "volume", "卷": "volume",
    "part": "part", "篇": "part", "部": "part",
    "scene": "scene", "场景": "scene",
}

_BASE_PLAN_FIELDS = ("premise", "major_conflict", "key_turning_points",
                     "start_state", "end_state")
PLANNING_FIELDS = {
    "volume": _BASE_PLAN_FIELDS,
    "part": _BASE_PLAN_FIELDS + ("continuity_notes",),
    "scene": _BASE_PLAN_FIELDS + ("continuity_notes",),
}
PLANNING_LIMITS = {
    "premise": 1000,
    "major_conflict": 2000,
    "start_state": 2000,
    "end_state": 2000,
}
MAX_TURNING_POINTS = 20

STATE_CARD_FIELDS = (
    "participation_scope", "current_goal", "start_state", "planned_end_state",
    "arc_progress", "psychological_state", "public_state", "hidden_state",
)
STATE_LIMITS = {
    "current_goal": 1000,
    "start_state": 2000,
    "planned_end_state": 2000,
    "psychological_state": 1000,
    "public_state": 1000,
    "hidden_state": 1000,
}
_STATE_KINDS = ("character", "faction")
_PARTICIPANT_KINDS = ("character", "location", "faction", "item", "concept")


class LayeredCardError(ValueError):
    """分层状态卡格式/字段/层级不合法。"""


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


def cards_path(root: str | Path = ".") -> Path:
    return Path(root) / CARDS_REL


def _empty_state() -> Dict[str, Any]:
    return {
        "schema": 1,
        "planning": {k: {} for k in PLANNING_LEVELS},
        "entity_states": {"volume": {}},
        "chapter_scopes": {},
    }


def _load(root: str | Path = ".") -> Dict[str, Any]:
    p = cards_path(root)
    if not p.exists():
        return _empty_state()
    try:
        data = json.loads(read_text(p))
    except (OSError, ValueError, UnicodeError) as e:
        raise LayeredCardError("分层状态卡读不出来（%s）；没有覆盖原文件" % str(e)[:160])
    if not isinstance(data, dict):
        raise LayeredCardError("分层状态卡格式不对（顶层不是对象）；没有覆盖原文件")
    data.setdefault("schema", 1)
    planning = data.get("planning")
    if planning is None:
        planning = {k: {} for k in PLANNING_LEVELS}
    if not isinstance(planning, dict):
        raise LayeredCardError("分层状态卡的 planning 不是对象；没有覆盖原文件")
    for lv in PLANNING_LEVELS:
        if lv not in planning:
            planning[lv] = {}
        if not isinstance(planning[lv], dict):
            raise LayeredCardError("分层状态卡 planning.%s 不是对象；没有覆盖原文件" % lv)
    data["planning"] = planning
    es = data.get("entity_states")
    if es is None:
        es = {"volume": {}}
    if not isinstance(es, dict):
        raise LayeredCardError("分层状态卡的 entity_states 不是对象；没有覆盖原文件")
    if not isinstance(es.get("volume"), dict):
        es["volume"] = {}
    data["entity_states"] = es
    cs = data.get("chapter_scopes")
    if cs is None:
        cs = {}
    if not isinstance(cs, dict):
        raise LayeredCardError("分层状态卡的 chapter_scopes 不是对象；没有覆盖原文件")
    data["chapter_scopes"] = cs
    return data


def _save(root: str | Path, state: Dict[str, Any]) -> None:
    p = cards_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    write_text(p, json.dumps(state, ensure_ascii=False, indent=2))


def load_cards(root: str | Path = ".") -> Dict[str, Any]:
    """只读返回分层状态卡视图；缺文件返回 exists=False 的空壳（不编卡）。"""
    state = _load(root)
    out = copy.deepcopy(state)
    out["exists"] = cards_path(root).is_file()
    return out


def _norm_level(value: Any) -> str:
    s = str(value or "").strip()
    lv = _LEVEL_ALIASES.get(s) or _LEVEL_ALIASES.get(s.lower())
    if not lv:
        raise LayeredCardError("规划卡层级只能是 volume / part / scene（卷 / 篇 / 场景）")
    return lv


def _norm_key(value: Any, label: str) -> str:
    if isinstance(value, bool) or value is None:
        raise LayeredCardError("%s不能为空" % label)
    s = str(value).strip()
    if not s:
        raise LayeredCardError("%s不能为空" % label)
    return s


def _text(value: Any, label: str, max_len: Optional[int] = None,
          required: bool = False) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise LayeredCardError("%s必须是字符串" % label)
    if required and not value.strip():
        raise LayeredCardError("%s不能为空" % label)
    if max_len is not None and len(value) > max_len:
        raise LayeredCardError("%s太长了（最多 %d 字，现在 %d 字）"
                               % (label, max_len, len(value)))
    return value


def _text_keep(existing: Dict[str, Any], field: str, value: Any, label: str,
               max_len: Optional[int] = None) -> str:
    if value is None:
        value = existing.get(field) if isinstance(existing, dict) else ""
    return _text(value, label, max_len=max_len)


def _turning_points(value: Any, existing: Any) -> List[str]:
    if value is None:
        value = existing if isinstance(existing, list) else []
    if not isinstance(value, (list, tuple)):
        raise LayeredCardError("key_turning_points 必须是列表（最多 %d 条）" % MAX_TURNING_POINTS)
    if len(value) > MAX_TURNING_POINTS:
        raise LayeredCardError("key_turning_points 最多 %d 条（现在 %d 条）"
                               % (MAX_TURNING_POINTS, len(value)))
    out = []
    for i, item in enumerate(value, 1):
        if not isinstance(item, str) or not item.strip():
            raise LayeredCardError("第 %d 条关键转折点为空或不是文字" % i)
        out.append(item.strip())
    return out


def _plan_field_value(existing: Dict[str, Any], field: str, value: Any,
                      provided: Any) -> Any:
    if field == "key_turning_points":
        return _turning_points(provided, existing.get(field))
    label = {
        "premise": "前提", "major_conflict": "主要冲突",
        "start_state": "开始状态", "end_state": "结束状态",
        "continuity_notes": "连续性备注",
    }.get(field, field)
    return _text_keep(existing, field, provided, label, PLANNING_LIMITS.get(field))


def save_planning_card(root: str | Path = ".", level: Any = None, card_id: Any = None,
                       *, volume: Any = None, part: Any = None,
                       premise: Any = None, major_conflict: Any = None,
                       key_turning_points: Any = None, start_state: Any = None,
                       end_state: Any = None, continuity_notes: Any = None,
                       confirmed: bool = False) -> Tuple[bool, Any]:
    """新增/更新一张卷/篇/场景规划卡（未传字段沿用旧值；新建留空）。"""
    if confirmed is not True:
        return False, "保存分层规划卡必须由作者确认（缺少确认标记）"
    try:
        lv = _norm_level(level)
        cid = _norm_key(card_id, "规划卡编号")
        state = _load(root)
        level_map = state["planning"][lv]
        existing = level_map.get(cid)
        existing = dict(existing) if isinstance(existing, dict) else {}
        parent_vol = ""
        parent_part = ""
        if lv == "volume":
            if volume not in (None, "") or part not in (None, ""):
                raise LayeredCardError("卷卡没有上一级 volume/part 字段")
            if continuity_notes not in (None, "") and str(continuity_notes).strip():
                raise LayeredCardError("只有篇卡和场景卡有连续性备注（continuity_notes）")
        elif lv == "part":
            if part not in (None, ""):
                raise LayeredCardError("篇卡的上级只有卷，不接受 part 字段（卡编号就是篇编号）")
            pv = str(volume).strip() if volume not in (None, "") else str(existing.get("volume") or "")
            if not pv:
                raise LayeredCardError("篇卡必须写所属卷（volume）")
            if existing.get("volume") and existing.get("volume") != pv:
                raise LayeredCardError("已有篇卡不能改所属卷（%s → %s）"
                                       % (existing.get("volume"), pv))
            if pv not in state["planning"]["volume"]:
                raise LayeredCardError("没有这张卷卡：%s（先建卷卡，再建它下面的篇卡）" % pv)
            parent_vol = pv
        else:
            pv = str(volume).strip() if volume not in (None, "") else str(existing.get("volume") or "")
            pp = str(part).strip() if part not in (None, "") else str(existing.get("part") or "")
            if not pv or not pp:
                raise LayeredCardError("场景卡必须写所属卷和所属篇（volume / part）")
            if existing.get("volume") and existing.get("volume") != pv:
                raise LayeredCardError("已有场景卡不能改所属卷")
            if existing.get("part") and existing.get("part") != pp:
                raise LayeredCardError("已有场景卡不能改所属篇")
            p_card = state["planning"]["part"].get(pp)
            if not isinstance(p_card, dict):
                raise LayeredCardError("没有这张篇卡：%s（先建篇卡，再建场景卡）" % pp)
            if p_card.get("volume") != pv:
                raise LayeredCardError("篇卡 %s 属于卷 %s，不属于卷 %s"
                                       % (pp, p_card.get("volume"), pv))
            parent_vol, parent_part = pv, pp

        rec = dict(existing)
        rec["id"] = cid
        if lv == "part":
            rec["volume"] = parent_vol
        elif lv == "scene":
            rec["volume"] = parent_vol
            rec["part"] = parent_part
        for field in PLANNING_FIELDS[lv]:
            provided = {
                "premise": premise, "major_conflict": major_conflict,
                "key_turning_points": key_turning_points,
                "start_state": start_state, "end_state": end_state,
                "continuity_notes": continuity_notes,
            }.get(field)
            rec[field] = _plan_field_value(existing, field, None, provided)
        rec["updated_at"] = _now()
        level_map[cid] = rec
        _save(root, state)
        return True, copy.deepcopy(rec)
    except LayeredCardError as e:
        return False, str(e)


def _participants_list(root: str | Path, value: Any) -> List[str]:
    if value is None:
        return []
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple)):
        raise LayeredCardError("participants 必须是实体编号列表")
    reg = er.valid_ids(root)
    out: List[str] = []
    for raw in value:
        if not isinstance(raw, str) or not raw.strip():
            raise LayeredCardError("participants 只能填已有实体编号；空值或非字符串不接受")
        eid = raw.strip()
        ent = reg.get(eid)
        if not ent:
            raise LayeredCardError("不是已有实体编号：%s（不能填名字）" % eid)
        if ent.get("kind") not in _PARTICIPANT_KINDS:
            raise LayeredCardError("参与实体不能是规则/未知类别：%s" % eid)
        if eid not in out:
            out.append(eid)
    return out


def save_entity_state_card(root: str | Path = ".", volume: Any = None, entity_id: Any = None,
                           *, participation_scope: Any = None, current_goal: Any = None,
                           start_state: Any = None, planned_end_state: Any = None,
                           arc_progress: Any = None, psychological_state: Any = None,
                           public_state: Any = None, hidden_state: Any = None,
                           confirmed: bool = False) -> Tuple[bool, Any]:
    """新增/更新角色或势力在某卷的状态卡（未传字段沿用旧值；新建留空）。"""
    if confirmed is not True:
        return False, "保存分卷状态卡必须由作者确认（缺少确认标记）"
    try:
        vol = _norm_key(volume, "卷编号")
        eid = _norm_key(entity_id, "实体编号")
        reg = er.valid_ids(root)
        ent = reg.get(eid)
        if not ent:
            raise LayeredCardError("不是已有实体编号：%s（不能填名字）" % eid)
        if ent.get("kind") not in _STATE_KINDS:
            raise LayeredCardError("只有角色或势力能建分卷状态卡：%s 是%s"
                                   % (eid, ent.get("kind_label") or ent.get("kind")))
        state = _load(root)
        vmap = state["entity_states"]["volume"].setdefault(vol, {})
        if not isinstance(vmap, dict):
            raise LayeredCardError("entity_states.volume.%s 不是对象；没有覆盖原文件" % vol)
        existing = vmap.get(eid)
        existing = dict(existing) if isinstance(existing, dict) else {}
        rec = dict(existing)
        rec["entity_id"] = eid
        rec["kind"] = ent["kind"]
        rec["volume"] = vol
        values = {
            "participation_scope": participation_scope,
            "current_goal": current_goal,
            "start_state": start_state,
            "planned_end_state": planned_end_state,
            "arc_progress": arc_progress,
            "psychological_state": psychological_state,
            "public_state": public_state,
            "hidden_state": hidden_state,
        }
        for field in STATE_CARD_FIELDS:
            provided = values.get(field)
            if field == "arc_progress":
                if provided is None:
                    provided = existing.get("arc_progress", 0)
                if isinstance(provided, bool) or not isinstance(provided, int):
                    raise LayeredCardError("arc_progress 必须是 0–100 的整数")
                if provided < 0 or provided > 100:
                    raise LayeredCardError("arc_progress 必须在 0–100 之间（现在 %d）" % provided)
                rec[field] = provided
            else:
                label = {
                    "participation_scope": "参与程度", "current_goal": "当前目标",
                    "start_state": "开始状态", "planned_end_state": "计划结束状态",
                    "psychological_state": "心理状态", "public_state": "公开状态",
                    "hidden_state": "隐藏状态",
                }.get(field, field)
                rec[field] = _text_keep(existing, field, provided, label, STATE_LIMITS.get(field))
        rec["updated_at"] = _now()
        vmap[eid] = rec
        _save(root, state)
        return True, copy.deepcopy(rec)
    except LayeredCardError as e:
        return False, str(e)


def set_chapter_scope(root: str | Path = ".", chapter: Any = None, *,
                      volume: Any = None, part: Any = None, scene: Any = None,
                      participants: Any = None,
                      confirmed: bool = False) -> Tuple[bool, Any]:
    """设置某章对应的当前段（卷/篇/场景 + 参与实体编号）。"""
    if confirmed is not True:
        return False, "设置章段映射必须由作者确认（缺少确认标记）"
    try:
        if isinstance(chapter, bool):
            raise LayeredCardError("章号必须是从 1 开始的整数")
        n = int(chapter)
        if n <= 0:
            raise LayeredCardError("章号必须是从 1 开始的整数")
        state = _load(root)
        key = str(n)
        entry = dict(state["chapter_scopes"].get(key) or {})
        for field, value in (("volume", volume), ("part", part), ("scene", scene)):
            if value is not None:
                entry[field] = _norm_key(value, field)
        if participants is not None:
            entry["participants"] = _participants_list(root, participants)
        entry["updated_at"] = _now()
        state["chapter_scopes"][key] = entry
        _save(root, state)
        return True, copy.deepcopy(entry)
    except (LayeredCardError, TypeError, ValueError) as e:
        return False, str(e)
