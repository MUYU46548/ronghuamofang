# -*- coding: utf-8 -*-
"""设定集摘要（大纲阶段的内联 canon）—— 解决"大纲阶段只看得到一个文件路径"。

## 为什么（台账三·“设定库闭环：大纲注入”）

stage2 的输入一直是 `- 设定集: <绝对路径>`，让模型自己 read_file。模型读不读、
读多少、读哪几条，全不受控。实测设定集 69 KB（含 hundreds 条 vault 词条）时，
模型通常只翻到前十几个角色就开始写大纲 —— 结果是**伏笔和时间线从没进过大纲**，
到了 stage4 才第一次被看见，那时结构已经定了。

本模块把设定集压成一份**有预算、有结构**的摘要，直接内联进 stage2 任务：

| 段 | 内容 | 为什么必须在 |
|---|---|---|
| 角色 | 名字 / 身份 / 性格（≤3）/ 关系（≤3） | 大纲的"谁推动什么"靠它 |
| 世界 | 地点 / 势力 / 世界规则 / 物品（名 + 一句描述） | 场景调度与冲突来源 |
| 伏笔 | plot_fragments 全量（按预算） | 大纲阶段就要决定哪条在哪一卷兑现 |
| 时间线 | timeline 全量（按预算） | 起承转合的"时间跨度" |
| vault 补充 | 设定集里**还没有**的 vault 词条（名 + 摘要） | 词条没归并进来时，大纲也不该视而不见 |

## 判据

- **预算硬裁**，且裁掉多少条**必须写出来**，并**点名是哪一段被裁的** ——
  静默截断会让人以为设定集只有这么多；只说"另有 N 行"则让人看不出
  "时间线一条都没进去"（2026-12-02 实测就是这样）。
- 相同名字只出现一次（角色 / 地点 / vault 补充之间去重）。
- 读不到 / 格式坏 → 返回空块 + 原因，**不抛异常**（大纲不该因设定集小问题而停），
  但调用方要打印出来。

## 2026-12-02 修：伏笔与时间线此前一个字都没进大纲

`stage1_consolidate` 产出的 `plot_fragments` / `timeline` 是 **dict**
（`{"id","summary","source","status"}` / `{"event","year","year_text","locked"}`），
而本模块原先直接 `str(f)` —— 渲染成整条 **Python dict 字面量**：

```
- {'id': 'f001', 'source': '《枕流夜航》暂定大纲', 'summary': '第一卷开篇：…', 'status': 'unused'}
```

作者真书实测（10 角色 / 30 伏笔 / 28 时间线）：

| 段 | 现状 | 真正该渲染的字数 |
|---|---|---|
| 伏笔 30 条 | 5,590 字 | 3,112 字 |
| 时间线 28 条 | 5,916 字 | 1,295 字 |

两段合计吃掉 11,506 字 = 摘要预算（4,200）的 **274%**，于是
**时间线段在 block 里只剩标题行**，模型从头到尾没看到过一条时间线 ——
而这恰恰是本模块存在的第一个理由（见上文"为什么"）。

`test_setting_closure.py` 当时用的是字符串形态的夹具
（`"plot_fragments": ["怀表的来历没有交代", ...]`），所以这条一直全绿。
现补 dict 形态夹具（P3d）。
"""
import json
from pathlib import Path

from utils.file_io import read_text
from utils.setting_schema import base_name

#: 摘要总预算（字）。2026-12-02 由 4,200 提到 8,000：
#: 修掉 dict 渲染后，作者这本书四段合计约 5,700 字 —— 4,200 装不下，
#: 时间线仍会被裁光（等于没修）。本模块只在 stage2（大纲）与 handoff（交接稿）
#: 两处调用，**不是每章都发**，所以宽一点代价很小；8,000 字约占
#: stage2 单次输入预算（30,000 token 目标）的 1/3。
DEFAULT_BUDGET = 8000

#: 段名 → 提示行里的称呼（裁剪报告要点名"哪一段"被裁，不能只报总数）
SECTION_LABELS = {
    "characters": "角色",
    "world": "地点势力",
    "fragments": "伏笔",
    "timeline": "时间线",
}

#: 角色行里"性格/关系"各列几条、每条多长。
#: 为什么限：trait 是一整句（实测每条约 35 字），`n=3` 只限条数不限长度 →
#: 单个角色行 210 字，10 个角色就吃掉角色段 2,105 字。摘要是指引，不是原文；
#: 要看原句请读 `path_setting`（任务书里本来就有这条出路）。
TRAIT_MAX = 2
TRAIT_CHARS = 28
RELATION_MAX = 2
RELATION_CHARS = 22



def _one_line(v, limit=60):
    s = str(v or "").replace("\n", " ").strip()
    return s[:limit] + ("…" if len(s) > limit else "")


def _traits(c, n=TRAIT_MAX, chars=TRAIT_CHARS):
    """性格：最多 n 条、每条 chars 字。

    2026-12-02：原先 `n=3` 只限条数不限长度，而 trait 是整句
    （实测"话少，但不是不爱说话——说话前先想这一句能不能收回；他说过…"共 52 字），
    单角色行到 245 字，10 个角色吃掉角色段 2,105 字，把时间线挤没了。
    超出的用 `…` 标出来，不假装这就是全部。
    """
    t = c.get("traits")
    if isinstance(t, list):
        vals = [str(x).strip() for x in t if str(x).strip()]
    else:
        vals = [str(t).strip()] if str(t or "").strip() else []
    out = []
    for v in vals[:n]:
        if len(v) > chars:
            out.append(v[:chars] + "…")
        else:
            out.append(v)
    # 2026-12-02：原先追加的是 `等 N 条` —— 那是**内部计数**，会被原样发给模型
    # （实测摘要里出现"…、等 4 条"这种断句）。模型看到的是设定文本，不是日志。
    # 改成一句能读的话，并指明还有几条没进来（不假装这就是全部）。
    if len(vals) > n:
        out.append("（另有 %d 条未展开，详见设定集）" % (len(vals) - n))
    return out


def _relations(c, n=RELATION_MAX, chars=RELATION_CHARS):
    rel = c.get("relations")
    out = []
    if isinstance(rel, dict):
        for k, v in rel.items():
            desc = v.get("desc") if isinstance(v, dict) else v
            out.append("%s（%s）" % (k, _one_line(desc, chars)) if desc else str(k))
    elif isinstance(rel, list):
        for r in rel:
            if isinstance(r, dict):
                who = r.get("name") or r.get("to") or r.get("target")
                desc = r.get("desc") or r.get("relation") or r.get("type")
                if who:
                    out.append("%s（%s）" % (who, _one_line(desc, chars)) if desc else str(who))
            elif str(r).strip():
                out.append(str(r).strip())
    return out[:n]


def _entry_text(entry, keys, limit):
    """从 `plot_fragments` / `timeline` 的一条里取出**给人看的正文**。

    ## 为什么需要它（2026-12-02，实测事故）

    `stage1_consolidate` 产出的是 **dict**：
      plot_fragments → {"id","source","summary","status",...}
      timeline       → {"event","year","year_text","locked",...}
    原先这里写的是 `str(f)` —— 于是渲染成整条 Python dict 字面量
    （`- {'id': 'f001', 'source': '…', 'summary': '…'}`），
    比正文贵 2~5 倍，把摘要预算全吃掉，**时间线段被裁到一条不剩**。

    兼容三种历史形态：dict（当前）→ str（旧夹具与手写）→ 其它（尽力）。

    `merge_note` / `year_text` 一并接进正文：它们是**分歧本身**
    （"时点分歧：两说并存，未裁决"、"换算关系存在三种说法"），
    大纲阶段最该看见的就是"这里有两说"，藏起来等于假装问题不存在。
    """
    if isinstance(entry, dict):
        body = ""
        for k in keys:
            v = entry.get(k)
            if isinstance(v, str) and v.strip():
                body = v.strip()
                break
        if not body and entry.get("year") not in (None, ""):
            body = str(entry.get("year"))
        parts = [_one_line(body or json.dumps(entry, ensure_ascii=False), limit)]
        extra = []
        if entry.get("year_text") and str(entry["year_text"]).strip():
            extra.append(str(entry["year_text"]).strip())
        if entry.get("locked"):
            extra.append("locked")
        if entry.get("merge_note"):
            extra.append("待裁决：" + _one_line(entry["merge_note"], 60))
        if extra:
            parts.append("（%s）" % "；".join(extra))
        return "".join(parts)
    return _one_line(str(entry or ""), limit)



#: world 下要收进摘要的四个桶（与 `stage4_writing._extract_world_context` 的
#: `buckets` 同口径）。2026-12-02 修：原先只收 locations / factions ——
#: 作者真书实测 world 有 18+18+11(magic_system)+16(items) = 63 条，
#: 而摘要只喂了 36 条，**属性系统与物品一共 27 条从没进过大纲**。
#: 这与本模块"把设定集完整压给大纲阶段"的职责直接相悖。
WORLD_BUCKETS = ("locations", "factions", "magic_system", "items")


def _world_items(setting):
    """地点 / 势力 / 世界规则 / 物品。兼容 dict 分组与扁平字符串两种历史形态。"""
    w = setting.get("world")
    out = []
    if isinstance(w, dict):
        for key in WORLD_BUCKETS:
            for it in w.get(key) or []:
                if isinstance(it, dict) and it.get("name"):
                    out.append((str(it["name"]), _one_line(it.get("snippet") or it.get("desc")
                                                           or it.get("description"), 50)))
        # 历史形态：`{地理: "……"}` 这类“键名即条目名”的字符串值
        for k, v in w.items():
            if k in WORLD_BUCKETS or k in ("concepts", "all"):
                continue
            if isinstance(v, str) and v.strip():
                out.append((str(k), _one_line(v, 60)))
    return out


def _vault_extra(vault_path, known, budget_lines=12):
    """vault 里**尚未进入设定集**的词条（名 + 摘要），只列前若干条。"""
    if not vault_path:
        return [], 0
    try:
        from obsidian_bridge import scan_vault
        data = scan_vault(vault_path)
    except Exception:                                          # noqa: BLE001
        return [], 0
    extra = []
    for e in (data.get("characters") or []) + (data.get("world") or []):
        name = str((e or {}).get("name") or "").strip()
        if not name or base_name(name) in known:
            continue
        known.add(base_name(name))
        extra.append("%s：%s" % (name, _one_line(e.get("snippet"), 50)))
    return extra[:budget_lines], max(0, len(extra) - budget_lines)


def build(setting_path="data/setting/setting.json", vault_path=None,
          budget=DEFAULT_BUDGET):
    """返回 {"block", "stats", "error"}。任何异常都变成 error 字段，不抛。"""
    p = Path(setting_path)
    stats = {"characters": 0, "world": 0, "fragments": 0, "timeline": 0,
             "vault_extra": 0, "trimmed": 0, "chars": 0}
    if not p.exists():
        return {"block": "", "stats": stats,
                "error": "设定集不存在：%s（大纲阶段将只依据素材清单）" % p.as_posix()}
    try:
        setting = json.loads(read_text(p))
    except Exception as e:                                     # noqa: BLE001
        return {"block": "", "stats": stats, "error": "设定集解析失败：%r" % (e,)}
    if not isinstance(setting, dict):
        return {"block": "", "stats": stats, "error": "设定集顶层不是对象"}

    lines = ["## 设定集摘要（已内联；**不要**再逐条 read_file 去翻 setting.json）"]
    known = set()

    chars = [c for c in (setting.get("characters") or []) if isinstance(c, dict) and c.get("name")]
    if chars:
        lines.append("")
        lines.append("### 角色（%d）" % len(chars))
        for c in chars:
            known.add(base_name(str(c["name"])))
            bits = [_one_line(c.get("role") or c.get("description"), 40)]
            tr = _traits(c)
            if tr:
                bits.append("性格：" + "、".join(tr))
            rel = _relations(c)
            if rel:
                bits.append("关系：" + "；".join(rel))
            lock = "【locked】" if str(c.get("locked")).lower() in ("true", "1", "yes") else ""
            lines.append("- %s%s：%s" % (lock, c["name"], "；".join(b for b in bits if b)))
            stats["characters"] += 1

    world = _world_items(setting)
    if world:
        lines.append("")
        lines.append("### 地点 / 势力 / 规则 / 物品（%d）" % len(world))
        for name, desc in world:
            known.add(base_name(name))
            lines.append("- %s：%s" % (name, desc) if desc else "- %s" % name)
            stats["world"] += 1

    frags = [_entry_text(f, ("summary", "event", "desc", "text"), 120)
             for f in (setting.get("plot_fragments") or [])]
    frags = [f for f in frags if f]
    if frags:
        lines.append("")
        lines.append("### 伏笔 / 情节碎片（%d）——大纲必须决定哪一条在哪一卷兑现" % len(frags))
        lines += ["- " + f for f in frags]
        stats["fragments"] = len(frags)

    tl = [_entry_text(t, ("event", "summary", "desc", "text"), 120)
          for t in (setting.get("timeline") or [])]
    tl = [t for t in tl if t]
    if tl:
        lines.append("")
        lines.append("### 时间线（%d）" % len(tl))
        lines += ["- " + t for t in tl]
        stats["timeline"] = len(tl)

    extra, more = _vault_extra(vault_path, known)
    if extra:
        lines.append("")
        lines.append("### vault 里尚未归并的词条（%d，仅供大纲参考）" % len(extra))
        lines += ["- " + e for e in extra]
        stats["vault_extra"] = len(extra)
    if more:
        stats["trimmed"] += more

    # 预算硬裁：逐行放行，放不下的行跳过（**不是**"从尾部整段砍" ——
    # 原注释这么写，但代码一直是逐行 skip，两者不一致，2026-12-02 更正文字）。
    # 实务上因为各段是按"角色→地点→伏笔→时间线"的顺序拼的，被裁的总是靠后那几段，
    # 效果与"从尾部砍"接近，但**细节是单行粒度**：靠后的一段哪怕只差一行也会被切。
    body = "\n".join(lines)
    if len(body) > budget:
        # ⚠ 2026-11-23 修（实测 budget=120 时 body 长 242，超出 2 个字）：
        #   提示行"（另有 N 行未内联…）"原来是在**裁完之后**才追加的，
        #   它自己不占预算 —— 于是"裁到 budget"实际变成"budget + 提示行长度"。
        #   预算越小超得越离谱（提示行里还嵌着 p.as_posix() 的绝对路径，可长可短，
        #   所以在边界附近会**时红时绿**：这条单测 41 次通过、偶发一次报 242）。
        #   修法：先把提示行的额度**预留出来**，剩余预算才给正文；提示行本身也要
        #   在极端情况下截断，绝不越过 budget。
        #
        # 2026-12-02 补：**提示行必须点名是哪一段被裁的**。
        #   原先只报"另有 N 行未内联"，作者真书实测那一刻是
        #   "### 时间线（28）" 后面直接接"（另有 45 行未内联）" ——
        #   **时间线一条都没进去**，而提示行读起来像"只丢了一点边角"。
        #   现在按段统计，被裁光的段会被写成"时间线 28 条全未内联"。
        def note_of(n, dropped, sections, pth):
            tail = ""
            if sections:
                parts = []
                for key, cnt in sections:
                    label = SECTION_LABELS.get(key, "vault 词条" if key == "vault" else key)
                    parts.append("%s %d 行" % (label, cnt))
                tail = "（%s 被裁）" % "、".join(parts)
            return ("（另有 %d 行未内联%s：超出摘要预算 %d 字；"
                    "完整设定集见 %s）" % (n, tail, dropped, pth.as_posix()))

        # 先按"未知 dropped"估一个提示行长度上限：用最多行数（=len(lines)）粗估，
        # 这样预留一定够；真裁完再把实际 dropped 填回去，长度只会更短。
        reserve = len(note_of(len(lines), budget,
                              [(k, len(lines)) for k in SECTION_LABELS], p))
        keep, size = [], 0
        dropped = 0
        cur_sec = None
        sec_counts = {}
        limit = max(0, budget - reserve)

        def _section_of(head):
            """`### 角色（10）` → "characters"；认不出返回 None（不算进哪个段）。"""
            if head.startswith("vault"):
                return "vault"
            for key, label in SECTION_LABELS.items():
                if head.startswith(label):
                    return key
            return None

        for ln in lines:
            if ln.startswith("### "):
                cur_sec = _section_of(ln[4:])
            if size + len(ln) + 1 > limit:
                dropped += 1
                if cur_sec:
                    sec_counts[cur_sec] = sec_counts.get(cur_sec, 0) + 1
                continue
            keep.append(ln)
            size += len(ln) + 1
        dropped_by_section = list(sec_counts.items())
        note = note_of(dropped, budget, dropped_by_section, p)
        stats["dropped_sections"] = dropped_by_section
        # 兜底：万一 note 仍比预留长（路径极端长 / dropped 位数变多），就地截断。
        room = budget - size
        if room < len(note):
            note = note[:max(0, room)]
        if note:
            keep.append(note)
        stats["trimmed"] += dropped
        body = "\n".join(keep)
    stats["chars"] = len(body)
    return {"block": body, "stats": stats, "error": ""}
