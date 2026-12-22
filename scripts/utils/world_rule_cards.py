# -*- coding: utf-8 -*-
"""世界规则卡（2026-12-22，12-13 报告卡 7）。

## 数据

独立新文件 `data/state/world_rule_cards.json`（不迁移、不改旧 `config/world_rules.yaml` 与
`setting.json`）：

    {
      "schema": 1,
      "cards": [
        {
          "id": "wr-0001",
          "name": "...",                  # ≤80 字
          "category": "...",              # ≤40 字
          "statement": "...",             # ≤2000 字（规则正文）
          "scope_type": "global" | "entities",
          "scope_entity_ids": [...],      # 限定对象，最多 100 个；global 时为空
          "enforcement": "...",           # ≤1000 字（强制方式）
          "exceptions": [                 # 最多 20 条，每条 = 条件 + 效果，各 ≤500 字
            {"condition": "...", "effect": "..."}
          ],
          "rule_order": 1,                # 优先级顺序
          "status": "pending_confirmation" | "confirmed" | "discarded",
          "source": "config/world_rules.yaml#rules[0]",
          "notes": ["..."],
          "created_at": "...", "confirmed_at": "..."
        }
      ]
    }

主字段名沿用报告做法 7：`name / category / statement / scope_type / scope_entity_ids /
enforcement / exceptions / rule_order`；例外固定拆成 `condition` 与 `effect` 两个字段。

## 转换草稿

`draft_from_sources()` 读墨坊现有的两处规则条目（`config/world_rules.yaml` 的 `rules[]`、
`data/setting/setting.json` 的 `world.rules[]` 与顶层 `rules[]`），按上面的结构生成草稿：

- `status` 固定为 `pending_confirmation`（待作者确认），**确认前不会进入写作上下文**
  （`utils.writing_context` 只取 `status == "confirmed"` 的卡）；
- `forbidden` / `prefer` 会并进 `statement`（禁止出现：…；建议：…），避免丢信息；
- `severity` 映射为 `enforcement`（error → “违反即失败（error）”，warn → “只提示（warn）”），
  已有 `enforcement` 时原样使用；
- 例外：字符串按第一个冒号/箭头拆成条件与效果；字典认 `condition/条件/if/when` 与
  `effect/效果/then/result`，其它键并进条件；超过 20 条丢掉多余并记 warning；
- 规则正文超过 2000 字**不截断、不生成该条草稿**并记 warning（请拆分后重跑），
  其他超长字段截到上限并记 warning；
- 同名同正文（name + statement）已存在则跳过（幂等，可重复跑）。

## 作者确认

`draft_from_sources` / `confirm_card` / `discard_card` 都要求显式 `confirmed=True`
（作者动作）；没有模型生成规则正文的入口。`confirm_card` 把草稿改为 `confirmed` 并写
`confirmed_at`；`discard_card` 改为 `discarded`。确认/放弃后不能反悔（只读审计保留原卡）。
"""
from __future__ import annotations

import copy
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from utils.file_io import read_text, write_text

CARDS_REL = "data/state/world_rule_cards.json"
STATUSES = ("pending_confirmation", "confirmed", "discarded")
STATUS_LABELS = {
    "pending_confirmation": "待作者确认",
    "confirmed": "已确认",
    "discarded": "已放弃",
}
NAME_MAX = 80
CATEGORY_MAX = 40
STATEMENT_MAX = 2000
ENFORCEMENT_MAX = 1000
EXCEPTION_MAX = 20
EXCEPTION_FIELD_MAX = 500
SCOPE_MAX = 100

CARD_FIELDS = ("name", "category", "statement", "scope_type", "scope_entity_ids",
               "enforcement", "exceptions", "rule_order")


class RuleCardError(ValueError):
    """世界规则卡数据/输入不合法。"""


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


def cards_path(root: str | Path = ".") -> Path:
    return Path(root) / CARDS_REL


def _empty() -> Dict[str, Any]:
    return {"schema": 1, "cards": []}


def _load(root: str | Path = ".") -> Dict[str, Any]:
    p = cards_path(root)
    if not p.exists():
        return _empty()
    try:
        data = json.loads(read_text(p))
    except (OSError, ValueError, UnicodeError) as e:
        raise RuleCardError("世界规则卡读不出来（%s）；没有覆盖原文件" % str(e)[:160])
    if not isinstance(data, dict):
        raise RuleCardError("世界规则卡格式不对（顶层不是对象）；没有覆盖原文件")
    cards = data.get("cards")
    if cards is None:
        data["cards"] = []
    elif not isinstance(cards, list):
        raise RuleCardError("世界规则卡的 cards 不是列表；没有覆盖原文件")
    data.setdefault("schema", 1)
    return data


def _save(root: str | Path, state: Dict[str, Any]) -> None:
    p = cards_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    write_text(p, json.dumps(state, ensure_ascii=False, indent=2))


def load_cards(root: str | Path = ".") -> Dict[str, Any]:
    """只读返回 {schema, cards, exists}；缺文件 exists=False 空表。"""
    state = _load(root)
    out = copy.deepcopy(state)
    out["exists"] = cards_path(root).is_file()
    return out


def list_cards(root: str | Path = ".", status: Optional[str] = None) -> Dict[str, Any]:
    if status not in (None, "") and status not in STATUSES:
        raise RuleCardError("状态只能是 pending_confirmation / confirmed / discarded")
    state = _load(root)
    cards = [c for c in state.get("cards") or []
             if isinstance(c, dict) and (not status or c.get("status") == status)]
    summary = {s: sum(1 for c in state.get("cards") or []
                      if isinstance(c, dict) and c.get("status") == s) for s in STATUSES}
    return {"exists": cards_path(root).is_file(), "cards": copy.deepcopy(cards),
            "summary": summary}


def _next_id(cards: List[Dict[str, Any]]) -> str:
    used = {str(c.get("id")) for c in cards if isinstance(c, dict)}
    n = 1
    while ("wr-%04d" % n) in used:
        n += 1
    return "wr-%04d" % n


def _limit(value: Any, cap: int, label: str, notes: List[str]) -> str:
    s = str(value or "").strip()
    if len(s) > cap:
        notes.append("%s超过 %d 字，已截断（原 %d 字，请到卡里补全）" % (label, cap, len(s)))
        return s[:cap]
    return s


def _split_exception(item: Any, notes: List[str]) -> Optional[Dict[str, str]]:
    if isinstance(item, str):
        s = item.strip()
        if not s:
            return None
        m = re.split(r"[:：]|->|→|=>", s, maxsplit=1)
        if len(m) == 2:
            return {"condition": _limit(m[0], EXCEPTION_FIELD_MAX, "例外条件", notes),
                    "effect": _limit(m[1], EXCEPTION_FIELD_MAX, "例外效果", notes)}
        return {"condition": _limit(s, EXCEPTION_FIELD_MAX, "例外条件", notes), "effect": ""}
    if not isinstance(item, dict):
        notes.append("有一条例外不是文字或对象，已跳过")
        return None
    cond_keys = ("condition", "条件", "if", "when", "前提")
    eff_keys = ("effect", "效果", "then", "result", "后果", "结果")
    cond = ""
    eff = ""
    used = set()
    for k in cond_keys:
        if item.get(k) not in (None, ""):
            cond = str(item.get(k)).strip()
            used.add(k)
            break
    for k in eff_keys:
        if item.get(k) not in (None, ""):
            eff = str(item.get(k)).strip()
            used.add(k)
            break
    extra = []
    for k, v in item.items():
        if k in used:
            continue
        if v not in (None, ""):
            extra.append("%s：%s" % (k, v))
    if extra:
        cond = (cond + "；" if cond else "") + "；".join(extra)
    if not cond and not eff:
        return None
    return {"condition": _limit(cond, EXCEPTION_FIELD_MAX, "例外条件", notes),
            "effect": _limit(eff, EXCEPTION_FIELD_MAX, "例外效果", notes)}


def _convert_exceptions(raw: Any, notes: List[str]) -> List[Dict[str, str]]:
    if raw is None:
        return []
    if isinstance(raw, (str, dict)):
        raw = [raw]
    if not isinstance(raw, (list, tuple)):
        notes.append("exceptions 不是列表，已按空处理")
        return []
    if len(raw) > EXCEPTION_MAX:
        notes.append("例外超过 %d 条，多出的 %d 条未写入草稿"
                     % (EXCEPTION_MAX, len(raw) - EXCEPTION_MAX))
    out = []
    for item in raw[:EXCEPTION_MAX]:
        ex = _split_exception(item, notes)
        if ex:
            out.append(ex)
    return out


def _norm_scope(item: Dict[str, Any], notes: List[str], label: str) -> Tuple[str, List[str]]:
    raw_type = str(item.get("scope_type") or item.get("scope") or "global").strip()
    raw_ids = item.get("scope_entity_ids") or item.get("entity_ids") or []
    if raw_type in ("entities", "entity", "objects", "限定对象", "指定对象"):
        scope_type = "entities"
    elif raw_type in ("global", "全局", "全部", ""):
        scope_type = "global"
    else:
        notes.append("%s：未知适用范围 %r，按全局处理" % (label, raw_type))
        scope_type = "global"
    if isinstance(raw_ids, str):
        raw_ids = [raw_ids]
    ids = []
    if isinstance(raw_ids, (list, tuple)):
        for v in raw_ids:
            s = str(v).strip()
            if s and s not in ids:
                ids.append(s)
    elif raw_ids not in (None, ""):
        notes.append("%s：scope_entity_ids 不是列表，已忽略" % label)
    if len(ids) > SCOPE_MAX:
        notes.append("%s：限定对象超过 %d 个，多出的 %d 个未写入草稿"
                     % (label, SCOPE_MAX, len(ids) - SCOPE_MAX))
        ids = ids[:SCOPE_MAX]
    if scope_type == "global":
        ids = []
    elif not ids:
        notes.append("%s：适用范围写的是限定对象，但没有对象编号（请在卡里补）" % label)
    return scope_type, ids


def _statement_of(item: Dict[str, Any], notes: List[str], label: str) -> str:
    statement = str(item.get("statement") or item.get("规则正文") or "").strip()
    forbidden = item.get("forbidden") or []
    prefer = item.get("prefer") or []
    if isinstance(forbidden, str):
        forbidden = [forbidden]
    if isinstance(prefer, str):
        prefer = [prefer]
    parts = []
    if forbidden:
        parts.append("禁止出现：" + "、".join(str(x).strip() for x in forbidden if str(x).strip()))
    if prefer:
        parts.append("建议改用：" + "、".join(str(x).strip() for x in prefer if str(x).strip()))
    if parts:
        statement = (statement + "；" if statement else "") + "；".join(parts)
    if len(statement) > STATEMENT_MAX:
        return ""
    return statement


def _enforcement_of(item: Dict[str, Any]) -> str:
    ef = str(item.get("enforcement") or item.get("强制方式") or "").strip()
    if ef:
        return ef[:ENFORCEMENT_MAX]
    sev = str(item.get("severity") or "").strip().lower()
    if sev == "error":
        return "违反即失败（error）"
    if sev == "warn":
        return "只提示（warn）"
    return ""


def _read_sources(root: str | Path) -> Tuple[List[Tuple[str, Dict[str, Any]]], List[str]]:
    """读两处现有规则条目：返回 [(source_ref, item)] 与 warnings。"""
    root = Path(root)
    items: List[Tuple[str, Dict[str, Any]]] = []
    warnings: List[str] = []
    yp = root / "config" / "world_rules.yaml"
    if yp.is_file():
        try:
            from utils.config_io import load_config_yaml
            raw = load_config_yaml(str(yp)) or {}
            rules = raw.get("rules") if isinstance(raw, dict) else []
            if isinstance(rules, list):
                for i, it in enumerate(rules):
                    if isinstance(it, dict):
                        items.append(("config/world_rules.yaml#rules[%d]" % i, it))
                    else:
                        warnings.append("config/world_rules.yaml 第 %d 条不是对象，已跳过" % (i + 1))
            elif rules not in (None, []):
                warnings.append("config/world_rules.yaml 的 rules 不是列表")
        except Exception as e:                                 # noqa: BLE001
            warnings.append("config/world_rules.yaml 读不出来（%s: %s）"
                            % (type(e).__name__, str(e)[:120]))
    sp = root / "data" / "setting" / "setting.json"
    if sp.is_file():
        try:
            data = json.loads(read_text(sp))
            if not isinstance(data, dict):
                raise ValueError("顶层不是对象")
        except (OSError, ValueError, UnicodeError) as e:
            warnings.append("设定集读不出来（%s）；只从 config/world_rules.yaml 生成草稿"
                            % str(e)[:120])
            data = {}
        world = data.get("world") if isinstance(data, dict) else None
        for label, rules in (("world.rules", (world or {}).get("rules") if isinstance(world, dict) else None),
                             ("rules", data.get("rules") if isinstance(data, dict) else None)):
            if isinstance(rules, list):
                for i, it in enumerate(rules):
                    if isinstance(it, dict):
                        items.append(("data/setting/setting.json#%s[%d]" % (label, i), it))
                    else:
                        warnings.append("设定集 %s 第 %d 条不是对象，已跳过" % (label, i + 1))
            elif rules not in (None, []):
                warnings.append("设定集 %s 不是列表" % label)
    return items, warnings


def _draft_one(card_id: str, source: str, item: Dict[str, Any], order: int) -> Tuple[Optional[Dict[str, Any]], List[str]]:
    notes: List[str] = []
    label = str(item.get("name") or item.get("名称") or item.get("title") or "").strip()
    name = _limit(label or "未命名规则", NAME_MAX, "名称", notes)
    category = _limit(str(item.get("category") or item.get("类别") or "未分类").strip(),
                      CATEGORY_MAX, "类别", notes)
    statement = _statement_of(item, notes, label or name)
    if not statement:
        notes.append("规则正文超过 %d 字，未生成草稿（请拆分后重跑）" % STATEMENT_MAX)
        return None, notes
    scope_type, ids = _norm_scope(item, notes, label or name)
    enforcement = _enforcement_of(item)
    if len(enforcement) > ENFORCEMENT_MAX:
        enforcement = _limit(enforcement, ENFORCEMENT_MAX, "强制方式", notes)
    exceptions = _convert_exceptions(item.get("exceptions"), notes)
    try:
        order_val = int(item.get("rule_order", item.get("priority", order)))
    except (TypeError, ValueError):
        order_val = order
    card = {
        "id": card_id,
        "name": name,
        "category": category,
        "statement": statement,
        "scope_type": scope_type,
        "scope_entity_ids": ids,
        "enforcement": enforcement,
        "exceptions": exceptions,
        "rule_order": order_val,
        "status": "pending_confirmation",
        "source": source,
        "notes": notes,
        "created_at": _now(),
    }
    return card, notes


def draft_from_sources(root: str | Path = ".", confirmed: bool = False) -> Tuple[bool, Any]:
    """从现有规则条目生成草稿（status=待作者确认）。返回 (ok, {cards, created, skipped, warnings})。"""
    if confirmed is not True:
        return False, "生成世界规则草稿必须由作者确认（缺少确认标记）"
    try:
        items, warnings = _read_sources(root)
        state = _load(root)
        cards = state.get("cards") or []
        existing = {(str(c.get("name") or ""), str(c.get("statement") or ""))
                    for c in cards if isinstance(c, dict)}
        created, skipped = [], []
        for i, (source, item) in enumerate(items, 1):
            cid = _next_id(cards)
            card, notes = _draft_one(cid, source, item, i)
            if card is None:
                warnings.extend("%s：%s" % (source, n) for n in notes)
                continue
            key = (card["name"], card["statement"])
            if key in existing:
                skipped.append({"source": source, "name": card["name"]})
                continue
            existing.add(key)
            cards.append(card)
            created.append(dict(card))
        state["cards"] = cards
        _save(root, state)
        return True, {"cards": created, "created": len(created), "skipped": skipped,
                      "warnings": warnings}
    except RuleCardError as e:
        return False, str(e)


def confirm_card(root: str | Path = ".", card_id: Any = None,
                 confirmed: bool = False) -> Tuple[bool, Any]:
    if confirmed is not True:
        return False, "确认世界规则卡必须由作者确认（缺少确认标记）"
    return _set_status(root, card_id, "confirmed")


def discard_card(root: str | Path = ".", card_id: Any = None,
                 confirmed: bool = False) -> Tuple[bool, Any]:
    if confirmed is not True:
        return False, "放弃世界规则草稿必须由作者确认（缺少确认标记）"
    return _set_status(root, card_id, "discarded")


def _set_status(root: str | Path, card_id: Any, target: str) -> Tuple[bool, Any]:
    cid = str(card_id or "").strip()
    if not cid:
        return False, "缺少规则卡编号"
    state = _load(root)
    for c in state.get("cards") or []:
        if isinstance(c, dict) and c.get("id") == cid:
            if c.get("status") == target:
                return True, copy.deepcopy(c)
            if c.get("status") != "pending_confirmation":
                return False, "这条规则卡已经是%s，不能再改（%s）" % (
                    STATUS_LABELS.get(c.get("status"), c.get("status")), cid)
            c["status"] = target
            c["confirmed_at"] = _now()
            _save(root, state)
            return True, copy.deepcopy(c)
    return False, "没有这条世界规则卡：%s" % cid


def confirmed_cards(root: str | Path = ".") -> List[Dict[str, Any]]:
    """已确认的规则卡（供写作上下文用），按 rule_order / id 排序。只读。"""
    state = _load(root)
    cards = [c for c in state.get("cards") or []
             if isinstance(c, dict) and c.get("status") == "confirmed"]
    cards.sort(key=lambda c: (c.get("rule_order") if isinstance(c.get("rule_order"), int) else 0,
                              str(c.get("id") or "")))
    return [copy.deepcopy(c) for c in cards]


def pending_count(root: str | Path = ".") -> int:
    state = _load(root)
    return sum(1 for c in state.get("cards") or []
               if isinstance(c, dict) and c.get("status") == "pending_confirmation")
