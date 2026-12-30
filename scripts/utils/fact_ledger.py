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
- **闸门只读**：`check()` 不改任何正文、不从正文抽事实、不覆盖作者数据。
  （2026-12-30 第二刀：`save_ledger` / `save_card` 是作者在界面上录入用的写口，
  写前把旧文件备份到 `data/canon/history/`；它们不改正文。）

边界（本刀没做的，不许冒充已做）：完整时间线约束图、知情链、道具生命周期、
术语别名全量扫描、从正文自动抽三元组、“库词覆盖正文”硬拦；界面录入见
`console/src/PreWritePanel.vue`（`/canon/ledger` / `/canon/card`）。
"""
from __future__ import annotations

import json
import re
import shutil
import time
from pathlib import Path

from utils.file_io import read_text, write_text


FACTS_REL = Path("data") / "canon" / "facts.json"
CARDS_DIR_REL = Path("data") / "canon" / "cards"
HISTORY_REL = Path("data") / "canon" / "history"
MAX_HISTORY = 10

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


# ---------------------------------------------------------------- 作者录入（写口）
def history_dir(root="."):
    return Path(root) / HISTORY_REL


def _backup_file(p, root="."):
    """把将被覆盖的旧文件复制到 `data/canon/history/`（该文件名留最近 10 份）。"""
    p = Path(p)
    if not p.is_file():
        return
    d = history_dir(root)
    d.mkdir(parents=True, exist_ok=True)
    ts = time.strftime("%Y%m%d_%H%M%S")
    dest = d / ("%s_%s%s" % (p.stem, ts, p.suffix))
    n = 1
    while dest.exists():
        dest = d / ("%s_%s_%d%s" % (p.stem, ts, n, p.suffix))
        n += 1
    shutil.copy2(p, dest)
    mine = sorted(d.glob("%s_*%s" % (p.stem, p.suffix)))
    for old in mine[:-MAX_HISTORY]:
        try:
            old.unlink()
        except OSError:
            pass


def _str_list(v, *, field="字段"):
    """把“一行一个”或字符串列表规整为字符串列表；其他形状报错（不猜）。"""
    if v is None:
        return []
    if isinstance(v, str):
        return [x.strip() for x in v.splitlines() if x.strip()]
    if isinstance(v, (list, tuple)):
        out = []
        for x in v:
            s = str(x).strip()
            if s:
                out.append(s)
        return out
    raise ValueError("%s 必须是字符串列表或按行文本" % field)


def _role_map(v, *, field="字段"):
    """`{角色: [条目…]}`；字符串值也按行拆（兼容手写）。"""
    if v is None:
        return {}
    if not isinstance(v, dict):
        raise ValueError("%s 必须是 {角色: 字符串列表}" % field)
    out = {}
    for k, vals in v.items():
        key = str(k).strip()
        if not key:
            continue
        try:
            out[key] = _str_list(vals, field="%s[%s]" % (field, key))
        except ValueError:
            raise ValueError("%s[%s] 必须是字符串列表" % (field, key))
    return out


def save_ledger(root=".", facts=None, cognition=None):
    """保存事实台账（作者界面写口）。返回 `(ok, msg, saved)`。

    校验口径复用 `_parse_fact`：坏行直接拒收（带行号），不半截写入。
    `facts` = 事实；`cognition` = 人物认知/话术（单独存，不参与冲突判定）。
    """
    p = facts_path(root)
    existing = {}
    if p.is_file():
        try:
            ex = json.loads(read_text(p))
            if isinstance(ex, dict):
                existing = dict(ex)
        except Exception:                                      # noqa: BLE001
            existing = {}
    if facts is None:
        facts = []
    if not isinstance(facts, list):
        return False, "facts 必须是列表", None
    if cognition is None:
        cognition = []
    if not isinstance(cognition, list):
        return False, "cognition 必须是列表", None
    out_facts = []
    for i, raw in enumerate(facts, 1):
        ent, err = _parse_fact(raw, default_source="", default_state="open")
        if err:
            return False, "facts[%d] %s" % (i, err), None
        out_facts.append(ent)
    out_cog = []
    for i, raw in enumerate(cognition, 1):
        ent, err = _parse_fact(raw, default_source="", default_state="cognition")
        if err:
            return False, "cognition[%d] %s" % (i, err), None
        ent["who"] = str((raw or {}).get("who") or "").strip()
        out_cog.append(ent)
    ordered = {"version": 1, "facts": out_facts, "cognition": out_cog}
    for k, v in existing.items():
        if k not in ordered:
            ordered[k] = v
    try:
        _backup_file(p, root)
    except Exception as e:                                     # noqa: BLE001
        return False, "保存前备份旧台账失败（未写入）：%s" % str(e)[:120], None
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        write_text(p, json.dumps(ordered, ensure_ascii=False, indent=2) + "\n")
    except Exception as e:                                     # noqa: BLE001
        return False, "事实台账写不进：%s" % str(e)[:160], None
    return True, "已保存事实台账（%d 条事实 / %d 条人物认知；旧版已备份）" % (
        len(out_facts), len(out_cog)), ordered


def save_card(root=".", chapter=None, payload=None):
    """保存某章裁定卡（作者界面写口）。返回 `(ok, msg, saved)`。

    缺 `time_anchor` 直接拒收；`present/goals/locked_quotes` 是字符串列表，
    `knowledge/props` 是 `{角色: 字符串列表}`，`key_values` 每项
    `{subject, attribute, value}`（用 `_parse_fact` 校验）。没传的字段保留
    原值（不清空）—— 界面总是传全字段，手工 POST 少传不会误删。
    """
    data = payload if isinstance(payload, dict) else {}
    if chapter is None:
        chapter = data.get("chapter")
    try:
        n = int(chapter)
    except (TypeError, ValueError):
        return False, "chapter 必须是正整数", None
    if n < 1:
        return False, "chapter 必须是正整数", None
    p = card_path(root, n)
    existing = {}
    if p.is_file():
        try:
            ex = json.loads(read_text(p))
            if isinstance(ex, dict):
                existing = dict(ex)
        except Exception:                                      # noqa: BLE001
            existing = {}
    time_anchor = str(data.get("time_anchor", existing.get("time_anchor", ""))
                      or "").strip()
    if not time_anchor:
        return False, ("第%d章缺 time_anchor（每章的时间锚不能继承、不能空着）" % n), None

    def pick(key, default):
        if key in data:
            return data.get(key)
        return existing.get(key, default)

    try:
        present = _str_list(pick("present", []), field="present")
        goals = _str_list(pick("goals", []), field="goals")
        locked = _str_list(pick("locked_quotes", []), field="locked_quotes")
        knowledge = _role_map(pick("knowledge", {}), field="knowledge")
        props = _role_map(pick("props", {}), field="props")
    except ValueError as e:
        return False, "裁定卡字段不合规：%s" % str(e)[:160], None
    kv_raw = pick("key_values", [])
    if kv_raw is None:
        kv_raw = []
    if not isinstance(kv_raw, list):
        return False, "key_values 必须是列表", None
    key_values = []
    for i, item in enumerate(kv_raw, 1):
        ent, err = _parse_fact(item, default_source="本章裁定卡",
                               default_state="settled", require_subject=True)
        if err:
            return False, "key_values[%d] %s" % (i, err), None
        key_values.append({"subject": ent["subject"],
                           "attribute": ent["attribute"],
                           "value": ent["value"]})
    inherit_raw = pick("inherit", False)
    if isinstance(inherit_raw, bool):
        inherit = inherit_raw
    else:
        inherit = str(inherit_raw or "").strip().lower() in (
            "true", "1", "yes", "是", "上章")

    ordered = {
        "chapter": n,
        "time_anchor": time_anchor,
        "location": str(pick("location", "") or "").strip(),
        "present": present,
        "knowledge": knowledge,
        "props": props,
        "key_values": key_values,
        "goals": goals,
        "locked_quotes": locked,
        "inherit": inherit,
    }
    for k, v in existing.items():
        if k not in ordered:
            ordered[k] = v
    try:
        _backup_file(p, root)
    except Exception as e:                                     # noqa: BLE001
        return False, "保存前备份旧裁定卡失败（未写入）：%s" % str(e)[:120], None
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        write_text(p, json.dumps(ordered, ensure_ascii=False, indent=2) + "\n")
    except Exception as e:                                     # noqa: BLE001
        return False, "裁定卡写不进：%s" % str(e)[:160], None
    return True, "已保存第%d章裁定卡（旧版已备份）" % n, ordered
