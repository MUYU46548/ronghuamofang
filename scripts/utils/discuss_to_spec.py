# -*- coding: utf-8 -*-
"""把**已定稿的书级讨论**并进写前问询台的规格书（`briefing`）。**零 token、确定性**。

## 要治的断点（2026-12-02 实测）

写作讨论页能聊、能定稿（`POST /discuss/decide`），问询台能出 `setting.json`
（`POST /briefing/apply`），但**两者之间没有路** ——
`grep -r briefing scripts/utils/discussion.py` 零命中。

后果：聊得很透之后，用户还得再填一遍 15 题问卷；两份东西容易前后不一致，
而且"聊出来的结论"没有任何机制流进真正被流水线消费的设定集。

本模块把定稿的讨论结论搬进规格书的 `brain`，让 `apply` 一步出设定集。

## ⚠️ 别和 `utils/discuss_brief.py` 搞混

那个是**章级讨论的简报打包**（把一章的上下文打包成任务书贴给外部 Agent）。
本模块是**书级讨论结论 → 整本书规格书**的合并。两者名字像，职责完全不同。

## 三条纪律（与 `briefing` 同一套，不许放宽）

1. **只合并，不覆盖**。spec 里已有的字段一律保持原样 —— 用户手填的比讨论摘要重要。
   冲突时把讨论的版本记进 `_meta.discuss_conflicts`，由人决定，不由代码决定。
2. **只搬"定稿"的讨论**。`status == "decided"` 才进；还在聊的进 `_meta.discuss_pending`，
   只作提示。理由同 briefing 铁律 1：AI 无权替作者拍板。
3. **来源可追**。每条都写 `写作讨论：<topic>｜<内容>`，日后能查这句话哪来的。

## 为什么落在 `brain` 而不是新字段

`spec_to_setting` 只读 `brain` / `characters` / `relations` / `answers` 等既有键。
塞进 `brain` 就能被 `apply_to_setting` 消费，**不改 setting schema、不改 stage1**。
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from utils.file_io import read_text

#: 讨论定稿里能进 brain 的字段 → brain 里的键
DECIDED_FIELDS = (
    ("summary", "premise"),        # 一句话概括 = 故事内核（标量）
    ("must", "rules"),             # 必须做到（列表）
    ("must_not", "taboos"),        # 绝不出现（列表）
    ("voice", "voice"),            # 语言风格（列表）
    ("foreshadow_plant", "plant"),
    ("foreshadow_payoff", "payoff"),
    ("authority", "authority"),    # 裁判源：正文 > 设定 > 年表 > 旧稿
)

#: brain 的默认骨架。缺哪个补哪个，已有的一个字不动。
BRAIN_DEFAULTS = {
    "premise": "",
    "genre": "",
    "audience": "",
    "rules": [],
    "taboos": [],
    "voice": [],
    "plant": [],
    "payoff": [],
    "authority": [],
}


def decided_threads(root=None):
    """公开的只读入口：已定稿的书级讨论（预检用，不写任何东西）。

    2026-12-05：`/briefing/to-outline` 的预检要如实说出“有几条讨论已经定稿”，
    但它**不许写盘** —— 预检就写盘等于作者还没点就已经改了规格书。
    所以这里只透出 `_decided_threads` 的读那半边。
    """
    return _decided_threads(Path(root) if root else Path("."))


def _load_spec(base):
    p = base / "data" / "spec" / "spec.json"
    if not p.is_file():
        return {}
    try:
        d = json.loads(read_text(p))
        return d if isinstance(d, dict) else {}
    except Exception:                                          # noqa: BLE001
        return {}


def _decided_threads(base):
    """列出**已定稿**的书级讨论（`data/discuss/book/*.json`）。

    只读 `book` 段：章级讨论的结论属于某一章（"这章怎么写"），
    不该进整本书的规格书（"这本书是什么"）。
    """
    d = base / "data" / "discuss" / "book"
    if not d.is_dir():
        return [], []
    decided, pending = [], []
    for js in sorted(d.glob("*.json")):
        try:
            st = json.loads(read_text(js))
        except Exception:                                      # noqa: BLE001
            continue
        if not isinstance(st, dict):
            continue
        topic = st.get("topic") or js.stem
        if st.get("status") != "decided":
            pending.append({"topic": topic, "status": st.get("status") or "open"})
            continue
        # ⚠️ 约束在 `constraints` 子对象里，不在顶层（2026-12-02 读
        # discussion.decide 的写入口径：state.update({"constraints": cons, ...})）。
        # 按顶层读会得到一堆空列表 —— 合并"成功"但什么都没搬过去，是最难发现的假绿。
        cons = st.get("constraints") if isinstance(st.get("constraints"), dict) else {}
        decided.append({
            "topic": topic,
            "summary": st.get("summary") or "",
            "must": cons.get("must") or [],
            "must_not": cons.get("must_not") or [],
            "voice": cons.get("voice") or [],
            "foreshadow_plant": cons.get("foreshadow_plant") or [],
            "foreshadow_payoff": cons.get("foreshadow_payoff") or [],
            "authority": cons.get("authority") or [],
            "decided_at": st.get("decided_at") or "",
        })
    return decided, pending


def merge_into_spec(root=None):
    """把已定稿的书级讨论合并进 `spec.json`。返回 `(ok, msg, stats)`。

    **没有规格书时会从讨论直接造一份**（2026-12-02 改）。
    原来的行为是拒绝并提示"先去问询台答题"——但用户刚刚就在写作讨论里定稿了，
    再被指回去答题是**循环指路**（实测截图里就是这句），整条链等于断在这里。
    讨论稿本身就是内容：定稿的 summary/constraints 足够造出一份能通过
    `spec_to_setting` 校验的规格书，之后用户可以随时在问询台补全。

    幂等：同样的讨论重复合并不会长出重复条目（按 `来源｜内容` 去重）。
    """
    base = Path(root) if root else Path(".")
    spec = _load_spec(base)
    created = False
    if not spec:
        # 从讨论**新建**规格书：只放骨架，内容全部来自定稿讨论。
        spec = {"brain": {}, "characters": [], "relations": [],
                "answers": {}, "_meta": {"created_from": "discuss"}}
        created = True

    decided, pending = _decided_threads(base)
    if not decided:
        return False, ("没有已定稿的讨论。讨论页里把结论“定稿”之后才能合并"
                       "（还在聊的不算 —— 定稿是你本人拍板的动作）"), {
            "decided": 0, "pending": len(pending)}

    brain = spec.get("brain")
    if not isinstance(brain, dict):
        brain = {}
    for k, v in BRAIN_DEFAULTS.items():
        if k not in brain:
            brain[k] = ("" if isinstance(v, str) else [])

    meta = spec.setdefault("_meta", {})
    if not isinstance(meta, dict):
        meta = {}
        spec["_meta"] = meta
    conflicts = meta.setdefault("discuss_conflicts", [])
    if not isinstance(conflicts, list):
        conflicts = []
        meta["discuss_conflicts"] = conflicts

    merged, kept, conflicted = 0, 0, 0

    for th in decided:
        src = "写作讨论：" + str(th["topic"])
        for field, bkey in DECIDED_FIELDS:
            val = th.get(field)
            if not val:
                continue

            cur = brain.get(bkey)

            # ---- 列表字段：追加，按 tag 去重（幂等） ----
            if isinstance(cur, list):
                items = [val] if isinstance(val, str) else list(val)
                for it in items:
                    s = str(it).strip()
                    if not s:
                        continue
                    tag = "%s｜%s" % (src, s)
                    if tag in cur:
                        kept += 1
                        continue
                    cur.append(tag)
                    merged += 1
                brain[bkey] = cur
                continue

            # ---- 标量字段：有值就不覆盖，冲突记下来让人看 ----
            sval = str(val).strip()
            if not sval:
                continue
            cur_s = str(cur or "").strip()
            if not cur_s:
                brain[bkey] = sval
                merged += 1
            elif cur_s != sval:
                conflicts.append({"field": bkey, "kept": cur_s,
                                  "from_discuss": sval, "topic": th["topic"]})
                conflicted += 1
            else:
                kept += 1

    spec["brain"] = brain
    meta["discuss_merged_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    meta["discuss_pending"] = pending

    # 备份 + 写回：复用 briefing.save_spec（它已带历史备份 + 回读校验）
    try:
        from utils import briefing as bf
        ok, msg = bf.save_spec(spec, root=str(base))
        if not ok:
            return False, "合并后保存失败：" + str(msg), {}
    except Exception as e:                                     # noqa: BLE001
        return False, "保存规格书失败：%s: %s" % (type(e).__name__, str(e)[:120]), {}

    return True, ("已从 %d 条定稿讨论%s：新增 %d 项，已有保持不变 %d 项"
                  % (len(decided), "生成规格书" if created else "并进规格书",
                     merged, kept)), {
        "created": created,
        "decided": len(decided), "pending": len(pending),
        "merged": merged, "kept": kept, "conflicts": conflicted,
        "conflict_detail": conflicts[:8],
    }
