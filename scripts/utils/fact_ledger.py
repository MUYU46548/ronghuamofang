# -*- coding: utf-8 -*-
"""写前裁定卡 + 事实台账（P0-1，2026-12-29）。

## 要治的病（来自 OB35 七轮改稿账）

同一件事在稿里有多份互相矛盾的说法，没有任何东西规定哪一份算数：
术式三套来源、真名封印者两说、钥匙开两扇门、身份两说、后颈/前颈、
枪长一丈二尺（4 米）进电梯、步幅三步跨五米……这些都不是错字/标点，
而是**没有写前的裁判源**。见 `docs/OB35-人工改稿前后分析-20261229.md` P0-1
（本文件只实现第一刀的核心闸）。

## 两个数据文件（都在工作区自己盘上，不是方寸数据）

`data/canon/facts.json`
    {
      "version": 1,
      "facts": [
        {"subject": "主角", "attribute": "称谓", "value": "他",
         "source": "已发表正文", "state": "settled"}
      ],
      "cognition": [
        {"subject": "主角", "attribute": "随身器物来源", "value": "他记错了",
         "who": "主角", "source": "第3章", "state": "cognition"}
      ]
    }
    - `facts` 是事实；`cognition` 是人物认知/话术，**分栏**，允许与事实不同，
      不参与冲突判定（人物可以记错、说谎）。
    - `state`: `settled`（已裁/事实）/ `open`（待作者定）/ `cognition` /
      `superseded` / `rejected`；后三者不参与冲突。也接受中文同义写法。

`data/canon/cards/NN.json`（每章一张）
    {
      "chapter": 3,
      "time_anchor": "2025-11",
      "location": "旧城档案馆",
      "present": ["主角", "同伴"],
      "knowledge": {"主角": ["任务文书"]},
      "props": {"主角": ["长枪"]},
      "key_values": [
        {"subject": "主角", "attribute": "枪长", "value": "2米"}
      ],
      "goals": ["接任务", "确认委托"],
      "locked_quotes": ["作者原句……"],
      "inherit": true
    }
    - `inherit: true` 可继承上一章的可继承字段（地点/在场/知情/道具/关键数值/
      本章目标/原句锁定），**时间锚不继承**，每章必须自己写。

## 闸门（`check(root, chapter)`）

- **未启用**（`facts.json` 与 `cards/` 都不存在）→ `active=False, ok=True`：
  不破坏既有工作区；调用方必须说“未生效（不是通过）”。
- 启用后：缺台账/缺卡/JSON 坏、`time_anchor` 空、同一 `(主体, 属性)` 在本书
  事实与本章 `key_values` 中出现 ≥2 个不同有效值、枪长 >2.6m、步幅 >2m
  → issue；`ok=False`。
- **只读**：本模块不改任何正文、不从正文抽事实、不覆盖作者数据。

边界（本刀没做的，不许冒充已做）：完整时间线约束图、知情链、道具生命周期、
术语别名全量扫描、从正文自动抽三元组、“库词覆盖正文”硬拦、界面录入。
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from utils.file_io import read_text


FACTS_REL = Path("data") / "canon" / "facts.json"
CARDS_DIR_REL = Path("data") / "canon" / "cards"

#: 上一章可以传给下一章的字段；**time_anchor 不在里面**（每章必须自己写）。
INHERITABLE = ("location", "present", "knowledge", "props", "key_values",
               "goals", "locked_quotes")

STATE_ALIASES = {
    "settled": "settled", "已裁": "settled", "已定": "settled", "事实": "settled",
    "open": "open", "待定": "open", "待作者定": "open", "待裁": "open",
    "cognition": "cognition", "认知": "cognition", "话术": "cognition",
    "superseded": "superseded", "已被取代": "superseded",
    "rejected": "rejected", "已作废": "rejected", "已否": "rejected",
}
#: 不参与“同属性多值”冲突判定的状态。
IGNORED_STATES = {"cognition", "superseded", "rejected"}

#: 物理量常识上限：attribute 含任一别名时，换算为米后超过上限即 issue。
PHYSICAL_RULES = (
    (("枪长", "长枪", "枪身长度"), 2.6, "枪长"),
    (("步幅", "步长"), 2.0, "步幅"),
)
_UNIT_M = {
    "m": 1.0, "米": 1.0, "meter": 1.0, "meters": 1.0,
    "cm": 0.01, "厘米": 0.01, "mm": 0.001, "毫米": 0.001,
}
_NUM_UNIT_RE = re.compile(r"^\s*([-+]?\d+(?:\.\d+)?)\s*([^\d\s]*)\s*$")


def _norm_state(raw):
    s = str(raw or "").strip().lower()
    if not s:
        return "open"
    return STATE_ALIASES.get(s, s)


def _norm_value(val):
    return re.sub(r"\s+", "", str(val if val is not None else "")).strip()


def facts_path(root="."):
    return Path(root) / FACTS_REL


def cards_dir(root="."):
    return Path(root) / CARDS_DIR_REL


def card_path(root, chapter):
    return cards_dir(root) / ("%02d.json" % int(chapter))


def active(root="."):
    """是否启用了写前闸：facts.json 存在，或 cards/ 下有任一章 JSON。"""
    if facts_path(root).is_file():
        return True
    d = cards_dir(root)
    return d.is_dir() and any(p.is_file() and p.stem.isdigit() for p in d.glob("*.json"))


def load_ledger(root="."):
    """读 `data/canon/facts.json`。返回 {exists, ok, facts, cognition, error}。"""
    p = facts_path(root)
    if not p.is_file():
        return {"exists": False, "ok": True, "facts": [], "cognition": [],
                "error": ""}
    try:
        data = json.loads(read_text(p))
    except Exception as e:                                     # noqa: BLE001
        return {"exists": True, "ok": False, "facts": [], "cognition": [],
                "error": "facts.json 读不出（%s: %s）" % (type(e).__name__, str(e)[:120])}
    if not isinstance(data, dict):
        return {"exists": True, "ok": False, "facts": [], "cognition": [],
                "error": "facts.json 顶层不是对象"}
    facts = data.get("facts")
    cog = data.get("cognition", [])
    if not isinstance(facts, list):
        return {"exists": True, "ok": False, "facts": [], "cognition": [],
                "error": "facts.json 的 `facts` 字段缺失或不是列表"}
    if not isinstance(cog, list):
        return {"exists": True, "ok": False, "facts": [], "cognition": [],
                "error": "facts.json 的 `cognition` 字段不是列表"}
    return {"exists": True, "ok": True, "facts": facts, "cognition": cog,
            "error": ""}


def _parse_fact(raw, *, default_source="", default_state="open",
                require_subject=True):
    """把一条事实(raw) 规整为 `{subject, attribute, value, source, state}`。"""
    if not isinstance(raw, dict):
        return None, "不是对象"
    subject = str(raw.get("subject") or "").strip()
    attribute = str(raw.get("attribute") or raw.get("attr") or "").strip()
    value = raw.get("value")
    if value is None or str(value).strip() == "":
        return None, "缺 value"
    if require_subject and not subject:
        return None, "缺 subject"
    if not attribute:
        return None, "缺 attribute"
    return {
        "subject": subject,
        "attribute": attribute,
        "value": str(value).strip(),
        "source": str(raw.get("source") or default_source).strip(),
        "state": _norm_state(raw.get("state") or default_state),
    }, ""


def _is_empty(v):
    return v in (None, "", [], {})


def load_card(root=".", chapter=None, *, inherit=True):
    """读某章裁定卡；支持 `inherit: true` 从上一章继承可继承字段（时间锚不继承）。"""
    if chapter is None:
        return {"exists": False, "ok": True, "card": None, "error": "",
                "inherited": [], "warnings": []}
    p = card_path(root, chapter)
    if not p.is_file():
        return {"exists": False, "ok": True, "card": None, "error": "",
                "inherited": [], "warnings": []}
    try:
        data = json.loads(read_text(p))
    except Exception as e:                                     # noqa: BLE001
        return {"exists": True, "ok": False, "card": None,
                "error": "裁定卡读不出（%s: %s）" % (type(e).__name__, str(e)[:120]),
                "inherited": [], "warnings": []}
    if not isinstance(data, dict):
        return {"exists": True, "ok": False, "card": None,
                "error": "裁定卡顶层不是对象", "inherited": [], "warnings": []}
    card = dict(data)
    inherited, warnings = [], []
    flag = str(card.get("inherit") if card.get("inherit") is not None else "").lower()
    if inherit and int(chapter) > 1 and flag in ("true", "1", "yes", "prev",
                                                  "previous", "是", "上章"):
        prev = load_card(root, int(chapter) - 1, inherit=True)
        if prev.get("exists") and prev.get("ok") and isinstance(prev.get("card"), dict):
            pc = prev["card"]
            for key in INHERITABLE:
                if _is_empty(card.get(key)) and not _is_empty(pc.get(key)):
                    card[key] = pc[key]
                    inherited.append(key)
        else:
            warnings.append("inherit=true 但上一章裁定卡不存在或读不出（未继承）")
    return {"exists": True, "ok": True, "card": card, "error": "",
            "inherited": inherited, "warnings": warnings}


def find_conflicts(entries):
    """同一 `(subject, attribute)` 有 ≥2 个不同有效值 → issue 列表。

    `entries` 是已规整的 `{subject, attribute, value, source, state}`；
    `cognition` / `superseded` / `rejected` 不参与（人物认知不是事实矛盾）。
    """
    groups = {}
    for e in entries or []:
        if not isinstance(e, dict):
            continue
        if e.get("state") in IGNORED_STATES:
            continue
        sub = str(e.get("subject") or "").strip()
        attr = str(e.get("attribute") or "").strip()
        if not sub or not attr:
            continue
        groups.setdefault((sub, attr), []).append(e)
    issues = []
    for (sub, attr), items in groups.items():
        by_val = {}
        for e in items:
            v = _norm_value(e.get("value"))
            by_val.setdefault(v, []).append(e)
        if len(by_val) <= 1:
            continue
        shown = []
        for v, es in sorted(by_val.items()):
            srcs = sorted({e.get("source") or "未注明" for e in es})
            shown.append("%s（%s）" % (v, "/".join(srcs)))
        issues.append({
            "code": "fact_conflict",
            "subject": sub,
            "attribute": attr,
            "values": sorted(by_val.keys()),
            "detail": "同一属性有 %d 个不同值：%s=%s —— 未裁前不许开写"
                      % (len(by_val), attr, " / ".join(shown)),
        })
    return issues


def _raw_key_values(card):
    raw = (card or {}).get("key_values")
    if raw is None:
        return [], ""
    if isinstance(raw, dict):
        raw = [{"attribute": k, "value": v} for k, v in raw.items()]
    if not isinstance(raw, list):
        return [], "`key_values` 不是列表或对象"
    return raw, ""


def _value_meters(item):
    """把 `{value, unit}` 换成米；无法换算返回 (None, 原因)。"""
    raw_v = item.get("value")
    unit = str(item.get("unit") or "").strip()
    if isinstance(raw_v, (int, float)) and not isinstance(raw_v, bool):
        num, u = float(raw_v), unit
    else:
        m = _NUM_UNIT_RE.match(str(raw_v or ""))
        if not m:
            return None, "数值不是阿拉伯数字+单位"
        num, u = float(m.group(1)), (m.group(2) or unit)
    factor = _UNIT_M.get(u.strip().lower() if u else "m")
    if factor is None:
        return None, "单位不认识：%r" % u
    return num * factor, ""


def physical_issues(card, chapter=None):
    """本章裁定卡 `key_values` 的物理量常识上限检查（枪长 >2.6m、步幅 >2m）。"""
    raw, bad = _raw_key_values(card)
    issues, warnings = [], []
    if bad:
        issues.append({"code": "bad_key_values",
                       "detail": "本章裁定卡 %s" % bad})
        return issues, warnings
    for i, item in enumerate(raw):
        if not isinstance(item, dict):
            issues.append({"code": "bad_key_values",
                           "detail": "key_values[%d] 不是对象" % i})
            continue
        attr = str(item.get("attribute") or item.get("attr") or "").strip()
        if not attr:
            continue
        for aliases, limit, label in PHYSICAL_RULES:
            if not any(a in attr for a in aliases):
                continue
            meters, why = _value_meters(item)
            if meters is None:
                warnings.append("第%s章 key_values[%d] %s 无法换算（%s）—— 不判"
                                % (chapter if chapter is not None else "?", i, attr, why))
                break
            if meters > limit:
                issues.append({
                    "code": "physical_out_of_range",
                    "attribute": attr,
                    "value": str(item.get("value")),
                    "meters": round(meters, 3),
                    "detail": "第%s章 %s=%s（%.2f m）超过 %s 的常识上限 %.1f m"
                              % (chapter if chapter is not None else "?",
                                 attr, item.get("value"), meters, label, limit),
                })
            break
    return issues, warnings


def _card_key_entries(card):
    """把本章 key_values 作为事实条目（用于和台账对账）。无 subject 的跳过冲突。"""
    raw, bad = _raw_key_values(card)
    if bad:
        return []
    out = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        ent, err = _parse_fact(item, default_source="本章裁定卡",
                               default_state="settled", require_subject=True)
        if not err:
            out.append(ent)
    return out


def check(root=".", chapter=None):
    """写前闸：返回 `{active, ok, issues, warnings, chapter}`。

    `active=False` 时 `ok=True` 只表示“未启用”，**不是通过**——调用方要明说。
    """
    rootp = Path(root)
    act = active(rootp)
    res = {"active": act, "ok": True, "chapter": chapter,
           "issues": [], "warnings": []}
    if not act:
        return res
    issues, warnings = [], []
    ledger = load_ledger(rootp)
    entries = []
    if not ledger.get("exists"):
        issues.append({"code": "no_fact_ledger",
                       "detail": "已启用写前闸，但缺事实台账 data/canon/facts.json"})
    elif not ledger.get("ok"):
        issues.append({"code": "bad_fact_ledger", "detail": ledger.get("error") or "facts.json 读不出"})
    else:
        for i, raw in enumerate(ledger.get("facts") or []):
            ent, err = _parse_fact(raw, default_source="", default_state="open")
            if err:
                issues.append({"code": "bad_fact",
                               "detail": "facts[%d] %s" % (i, err)})
            else:
                entries.append(ent)

    card = None
    if chapter is not None:
        card_res = load_card(rootp, chapter)
        warnings.extend(card_res.get("warnings") or [])
        if not card_res.get("exists"):
            issues.append({"code": "no_chapter_card",
                           "detail": "第%d章缺裁定卡（data/canon/cards/%02d.json）—— "
                                     "先写时间锚与本章数值，再开写"
                                     % (int(chapter), int(chapter))})
        elif not card_res.get("ok"):
            issues.append({"code": "bad_chapter_card",
                           "detail": card_res.get("error") or "裁定卡读不出"})
        else:
            card = card_res.get("card") or {}
            if not str(card.get("time_anchor") or "").strip():
                issues.append({"code": "no_time_anchor",
                               "detail": "第%d章裁定卡缺 time_anchor（每章的时间锚不能继承、"
                                         "不能空着）" % int(chapter)})
            c_issues, c_warn = physical_issues(card, chapter)
            issues.extend(c_issues)
            warnings.extend(c_warn)
            entries.extend(_card_key_entries(card))

    issues.extend(find_conflicts(entries))
    res.update({"ok": not issues, "issues": issues, "warnings": warnings})
    return res


def summary(result):
    """一行摘要（供 stage4 日志/CLI 用）。"""
    r = result or {}
    if not r.get("active"):
        return "写前裁定卡/事实台账未配置 —— 写前闸门未生效（不是通过）"
    if r.get("ok"):
        return "写前裁定卡/事实台账通过"
    return "写前闸未通过（%d 项）：%s" % (
        len(r.get("issues") or []),
        "；".join(str(it.get("detail") or "") for it in (r.get("issues") or [])[:3]))
