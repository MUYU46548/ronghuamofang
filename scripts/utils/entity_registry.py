# -*- coding: utf-8 -*-
"""实体编号注册表（2026-12-22，12-13 报告卡 3）。

## 做什么

章后记录里的相关实体只收**已有实体编号**，不收裸名字、也不收别类编号。
本模块从当前设定集与工作区规则表里只读枚举实体，给每条一个稳定的、带类型的编号：

    character:<原生编号或自动编号>    # 角色
    location:<...>                   # 地点
    faction:<...>                    # 势力
    item:<...>                       # 物品
    rule:<...>                       # 规则（world.rules / config/world_rules.yaml）
    concept:<...>                    # 其他设定（含 magic_system、概念）

原生编号存在时（如设定集角色的 `c001`）直接沿用，拼成 ``character:c001``；没有原生
编号时用 ``<kind>:<名称 slug>-<sha1 前六位>`` 生成确定性编号。这样角色与地点同名的
情况不会撞号，裸名字（没有 ``kind:`` 前缀）或拿 ``location:c001`` 冒用角色编号都会
被查不到而拒绝。

## 数据来源（只读，不写盘）

- ``data/setting/setting.json``：``characters`` 以及 ``world`` 下的 locations /
  factions / items / magic_system / concepts / rules；``world`` 是列表时按条目的
  ``type`` / ``kind`` / ``category`` 归类。
- ``config/world_rules.yaml``：``rules[]``（只取有名称的规则）。

边界：
- 本模块只认条目有没有名称、编号；不猜谁是主角，也不替作者补设定。
- 没有设定集/规则表时返回 ``exists=False`` 和空列表 —— 不是“没有实体”，是读不到来源。
- 不落盘、不调模型；同一份设定集重复调用给同一组编号。
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from utils.file_io import read_text

SETTING_REL = "data/setting/setting.json"
WORLD_RULES_REL = "config/world_rules.yaml"

KINDS = ("character", "location", "faction", "item", "rule", "concept")
KIND_LABELS = {
    "character": "角色",
    "location": "地点",
    "faction": "势力",
    "item": "物品",
    "rule": "规则",
    "concept": "设定",
}

_WORLD_BUCKETS = {
    "characters": "character",
    "locations": "location",
    "factions": "faction",
    "items": "item",
    "magic_system": "concept",
    "concepts": "concept",
    "rules": "rule",
}
_KIND_WORDS = {
    "角色": "character", "人物": "character", "character": "character", "characters": "character",
    "地点": "location", "场景": "location", "location": "location", "locations": "location",
    "势力": "faction", "组织": "faction", "faction": "faction", "factions": "faction",
    "物品": "item", "道具": "item", "item": "item", "items": "item",
    "规则": "rule", "rule": "rule", "rules": "rule",
    "概念": "concept", "设定": "concept", "concept": "concept",
}
_NAME_KEYS = ("name", "名称", "title", "设定名", "名字")
_RAW_ID_KEYS = ("id", "编号", "entity_id")


def setting_path(root: str | Path = ".") -> Path:
    return Path(root) / SETTING_REL


def _slug(text: Any) -> str:
    s = str(text or "").strip().lower()
    s = re.sub(r"\s+", "-", s)
    s = re.sub(r"[^\w\u4e00-\u9fff-]+", "", s, flags=re.UNICODE)
    s = s.strip("-_.")[:36] or "x"
    return s


def _auto_id(kind: str, name: str) -> str:
    h = hashlib.sha1((kind + "\0" + name).encode("utf-8")).hexdigest()[:6]
    return "%s:%s-%s" % (kind, _slug(name), h)


def _kind_of_word(value: Any) -> Optional[str]:
    s = str(value or "").strip()
    if not s:
        return None
    return _KIND_WORDS.get(s) or _KIND_WORDS.get(s.lower())


def _entry_name(entry: Any) -> str:
    if isinstance(entry, dict):
        for k in _NAME_KEYS:
            v = entry.get(k)
            if v is not None and str(v).strip():
                return str(v).strip()
        return ""
    if isinstance(entry, str):
        # world 槽有时存成 “名称：说明” 一行，取冒号前面的名字。
        parts = re.split(r"[:：]", entry, maxsplit=1)
        return parts[0].strip()
    return ""


def _entry_raw_id(entry: Any) -> str:
    if not isinstance(entry, dict):
        return ""
    for k in _RAW_ID_KEYS:
        v = entry.get(k)
        if v is not None and str(v).strip():
            return str(v).strip()
    return ""


def _world_kind(entry: Any, bucket: str = "") -> str:
    if isinstance(entry, dict):
        for k in ("type", "kind", "category", "card_type", "kind_class", "entity_type"):
            got = _kind_of_word(entry.get(k))
            if got:
                return got
    got = _kind_of_word(bucket)
    return got or "concept"


def _add(entities: List[Dict[str, Any]], seen: Dict[str, str],
         errors: List[str], kind: str, name: str, raw_id: str = "",
         raw: Any = None, raw_map: Optional[Dict[str, Any]] = None) -> None:
    name = str(name or "").strip()
    if not name:
        return
    if kind not in KINDS:
        kind = "concept"
    eid = "%s:%s" % (kind, str(raw_id).strip()) if str(raw_id).strip() else _auto_id(kind, name)
    if eid in seen:
        if seen[eid] != name:
            errors.append("实体编号重复：%s（%s / %s），后一条未纳入"
                          % (eid, seen[eid], name))
        return
    seen[eid] = name
    entities.append({
        "id": eid,
        "kind": kind,
        "kind_label": KIND_LABELS.get(kind, kind),
        "name": name,
    })
    if raw_map is not None:
        raw_map[eid] = raw


def load_registry(root: str | Path = ".", include_raw: bool = False,
                  setting_rel: Optional[str] = None) -> Dict[str, Any]:
    """只读枚举当前实体。返回 {exists, entities, errors, counts, sources}。

    ``include_raw=True`` 时另给 ``raw_by_id``（仅供上下文组装等内部消费者拿原始资料；
    公开的 /chapter_records/entities 不传这个开关，避免把内部字段一起暴露）。
    """
    rootp = Path(root)
    rel = str(setting_rel or SETTING_REL)
    sp = rootp / rel
    entities: List[Dict[str, Any]] = []
    raw_map: Optional[Dict[str, Any]] = {} if include_raw else None
    seen: Dict[str, str] = {}
    errors: List[str] = []
    sources: List[str] = []
    exists = False

    if sp.is_file():
        try:
            data = json.loads(read_text(sp))
            if not isinstance(data, dict):
                raise ValueError("顶层不是对象")
            exists = True
            sources.append(rel)
        except (OSError, ValueError, UnicodeError) as e:
            errors.append("设定集读不出来（%s）；没有猜实体" % str(e)[:120])
            data = {}
        for entry in (data.get("characters") or []) if isinstance(data.get("characters"), list) else []:
            _add(entities, seen, errors, "character", _entry_name(entry),
                 _entry_raw_id(entry), raw=entry, raw_map=raw_map)

        world = data.get("world")
        if isinstance(world, dict):
            for bucket, items in world.items():
                if bucket in ("rules",):
                    kind = "rule"
                else:
                    kind = _WORLD_BUCKETS.get(str(bucket).lower(), "concept")
                if isinstance(items, dict):
                    items = [items]
                if not isinstance(items, list):
                    continue
                for entry in items:
                    _add(entities, seen, errors, kind, _entry_name(entry),
                         _entry_raw_id(entry), raw=entry, raw_map=raw_map)
        elif isinstance(world, list):
            for entry in world:
                _add(entities, seen, errors, _world_kind(entry), _entry_name(entry),
                     _entry_raw_id(entry), raw=entry, raw_map=raw_map)
        for key in ("rules",):
            items = data.get(key)
            if isinstance(items, list):
                for entry in items:
                    _add(entities, seen, errors, "rule", _entry_name(entry),
                         _entry_raw_id(entry), raw=entry, raw_map=raw_map)

    rp = rootp / WORLD_RULES_REL
    if rp.is_file():
        try:
            from utils.config_io import load_config_yaml
            raw = load_config_yaml(str(rp)) or {}
            rules = raw.get("rules") if isinstance(raw, dict) else []
            if isinstance(rules, list):
                n = 0
                for entry in rules:
                    if not isinstance(entry, dict):
                        continue
                    name = _entry_name(entry)
                    if name:
                        n += 1
                        _add(entities, seen, errors, "rule", name,
                             _entry_raw_id(entry), raw=entry, raw_map=raw_map)
                if n:
                    sources.append(WORLD_RULES_REL)
        except Exception as e:                                 # noqa: BLE001
            errors.append("规则表读不出来（%s: %s）；未纳入规则实体"
                          % (type(e).__name__, str(e)[:120]))

    counts: Dict[str, int] = {}
    for e in entities:
        counts[e["kind"]] = counts.get(e["kind"], 0) + 1
    out = {
        "exists": exists or bool(entities),
        "entities": entities,
        "errors": errors,
        "counts": counts,
        "sources": sources,
    }
    if include_raw:
        out["raw_by_id"] = raw_map or {}
    return out


def valid_ids(root: str | Path = ".") -> Dict[str, Dict[str, Any]]:
    """编号 → 实体条目（供章后记录校验）。"""
    return {e["id"]: e for e in load_registry(root).get("entities") or []}


def ids_by_kind(root: str | Path = ".") -> Dict[str, List[Dict[str, Any]]]:
    out: Dict[str, List[Dict[str, Any]]] = {k: [] for k in KINDS}
    for e in load_registry(root).get("entities") or []:
        out.setdefault(e["kind"], []).append(e)
    return out
