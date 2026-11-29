# -*- coding: utf-8 -*-
"""stage5 改稿裁定闸（2026-11-04，作者拍板 N1=B）。

问题
----
stage5 原先由模型直接改写并写进 `data/chapters/checked/`：**改完的稿直接变成成品**，
作者只能看 diff，不能逐条裁定。判定器即使判死，成品链仍由模型决定。

改法
----
模型产物先落 `data/chapters/checked_pending/NN.md`（暂存），按**段落**与 raw 对比
生成裁定项，逐条等作者勾"采用/不采用"；全部裁定完才合成 `checked/NN.md`。

判据（确定性，零 token）
------------------------
· 段落切分：空行分段（与全文其它模块一致）。
· 变化项：`difflib.SequenceMatcher` 的 replace / insert / delete，
  **equal 段不产生裁定项**——没改的地方不需要作者点头。
· 采用 = 用模型的新段；不采用 = 保留 raw 原段。
· 没有变化项 → 视为"无需裁定"，直接合成（合成结果与 raw 一致）。
· raw 或暂存稿在裁定后被改动 → 记录 `stale`，拒绝合成（防拿旧裁定套新稿）。

**只改了标点/空白的项并入最近的实质改动**（2026-11-15，P1-2）
--------------------------------------------------------------
Papilot 的口径：纯格式/空白改动不单独占一项裁定。这里落地成：
`replace` 项若去掉空白与标点后骨架完全相同（`_skeleton`），就不给作者一个
独立的格子，而是挂到**最近的实质改动**上（`folded_into` / `folds`）——
那一处怎么定，这些标点改法就怎么走。界面不再为一处标点让作者点一次按钮，
但痕迹都在 `items` 里，合成与追溯都不丢。

边界（如实声明，别当成“全都并了”）：
· 段落拆并（一段变两段）在骨架层面看是实质改动，仍单独成项；
· 本章一处实质改动都没有时不并 —— 没有可挂靠的地方，
  硬并会把“只修标点”的改法悄悄丢掉（那才是真丢东西）。

文件
----
    data/chapters/checked_pending/NN.md     模型改稿（暂存，不是成品）
    data/review/stage5/NN.json              裁定项与状态
    data/chapters/checked/NN.md             合成后才是成品

CLI
---
    python scripts/stage5_gate.py list
    python scripts/stage5_gate.py show 3
    python scripts/stage5_gate.py accept 3 --all
    python scripts/stage5_gate.py accept 3 --item 1 --item 3
    python scripts/stage5_gate.py apply 3
    python scripts/stage5_gate.py apply --all
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path

# 打包态自举（2026-11-29）：本模块从 `rewrite_ratio` 起会 `from utils.word_count import ...`，
# 于是它成了“有本地 import 的入口脚本” —— 装机版 embeddable python 的 _pth 里没有
# 脚本目录，缺这一行会 ModuleNotFoundError。判据：tests/unit/test_script_path_bootstrap.py。
sys.path.insert(0, str(Path(__file__).resolve().parent))

ROOT = Path(__file__).resolve().parents[1]
PENDING_REL = "data/chapters/checked_pending"
REVIEW_REL = "data/review/stage5"
CHECKED_REL = "data/chapters/checked"
RAW_REL = "data/chapters/raw"


def _root(root=None) -> Path:
    return Path(root) if root else Path(".")


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def paragraphs(text: str) -> list[str]:
    import re
    parts = re.split(r"\n\s*\n", (text or "").replace("\r\n", "\n"))
    return [p.strip() for p in parts if p.strip()]


def _skeleton(text: str) -> str:
    """去掉空白与标点后的“骨架”。

    判“只改了标点/空白”用它（确定性、零 token）：标点走 Unicode 类别
    `P*`，空白走 `isspace()` + `Z*`，另剔不可见格式字符（`Cf`，如零宽连接符）。
    不用词表 —— 词表只认某几种标点，换个语言的引号就漏。
    """
    import unicodedata
    out = []
    for ch in text or "":
        if ch.isspace():
            continue
        cat = unicodedata.category(ch)
        if cat.startswith("P") or cat.startswith("Z") or cat == "Cf":
            continue
        out.append(ch)
    return "".join(out)


def is_format_only(item: dict) -> bool:
    """这一项是不是“只改了标点/空白”（骨架不变）。"""
    if item.get("kind") != "replace":
        return False
    a, b = _skeleton(item.get("old")), _skeleton(item.get("new"))
    return bool(a) and a == b


def _fold(items: list[dict]) -> list[dict]:
    """把“只改标点/空白”的项并入最近的实质改动（P1-2，2026-11-15）。

    挂靠规则：按项在章内的顺序取**最近**的实质改动；等距时取前面那一个
    （作者是从上往下看的，往前挂更符合“这一段顺手也改了标点”的直觉）。
    本章一个实质改动都没有时**不并**（见模块 docstring 的边界）。
    """
    pos = {it["id"]: k for k, it in enumerate(items)}
    hosts = [it for it in items if not is_format_only(it)]
    if not hosts:
        return items
    for it in items:
        if not is_format_only(it):
            continue
        p = pos[it["id"]]
        host = min(hosts, key=lambda h: (abs(pos[h["id"]] - p), pos[h["id"]] > p))
        it["folded_into"] = host["id"]
        host.setdefault("folds", []).append(it["id"])
    return items


def actionable(meta_or_items) -> list[dict]:
    """还需要作者点头的项（并入的标点项不算 —— 它们跟着挂靠的那一处走）。"""
    items = meta_or_items.get("items") if isinstance(meta_or_items, dict) else meta_or_items
    return [it for it in (items or []) if not it.get("folded_into")]


def _accepted_of(by_id: dict, item: dict):
    """一项的**有效**裁定：并入的项取挂靠项的决定（可多级，带防环）。"""
    seen = set()
    cur = item
    while cur is not None and cur.get("folded_into"):
        try:
            nxt = int(cur["folded_into"])
        except (TypeError, ValueError):
            return None
        if nxt in seen:
            return None
        seen.add(nxt)
        cur = by_id.get(nxt)
    return None if cur is None else cur.get("accepted")


def layout_plan(raw_text: str, proposed_text: str, meta: dict) -> dict:
    """把两稿排成**阅读态**：每栏是一串段落，改过的段落带 item 号（P2-1）。

    为什么要有它：裁定面板原来只给“这一段的原文 / 改后”两个黑框，
    作者看不到改动在整页里的位置。这里用同一份 `blocks`（不再跑一次
    SequenceMatcher，避免分组漂移）把 raw 与暂存稿各排一遍，
    前端就能按成书的版面显示、把改动处标出来、点哪段定位到哪一处。

    条目形状：`{"item": 号或 None, "text": 段落}`。`None` = 没改动的段落。
    新增项在 raw 栏没有对应段落，删除项在 proposed 栏没有 —— 这是事实，不是缺数据。
    """
    a, b = paragraphs(raw_text), paragraphs(proposed_text)
    items = {int(it["id"]): it for it in meta.get("items") or []}
    raw_col, prop_col = [], []
    for blk in meta.get("blocks") or []:
        if blk.get("kind") == "equal":
            try:
                i1, i2 = blk["old"]
                j1, j2 = blk["new"]
            except (KeyError, TypeError, ValueError):
                continue
            for k in range(int(i1), int(i2)):
                raw_col.append({"item": None, "text": a[k]})
            for k in range(int(j1), int(j2)):
                prop_col.append({"item": None, "text": b[k]})
            continue
        it = items.get(int(blk.get("item")))
        if not it:
            continue
        if it.get("kind") != "insert":
            raw_col.append({"item": it["id"], "text": it.get("old", "")})
        if it.get("kind") != "delete":
            prop_col.append({"item": it["id"], "text": it.get("new", "")})
    return {"raw": raw_col, "proposed": prop_col}


def layout_for(chapter: int, meta: dict, root=None) -> dict | None:
    """读盘上两稿并排成阅读态；文件缺一份就返回 None（前端显式说“读不到”）。"""
    raw_p, pending_p, _, _ = _paths(chapter, root)
    if not raw_p.exists() or not pending_p.exists():
        return None
    try:
        raw = raw_p.read_text(encoding="utf-8")
        prop = pending_p.read_text(encoding="utf-8")
    except OSError:
        return None
    return layout_plan(raw, prop, meta or {})


def _plan(raw_text: str, proposed_text: str) -> tuple[list[dict], list[dict]]:
    """生成裁定项与重建计划（确定性）。

    为什么要有 blocks：`items` 是给人看的（id/kind/old/new），`blocks` 是给
    合成用的（按原文顺序记录"这一段怎么办"）。两者同一份数据，避免合成时
    再跑一次 SequenceMatcher 得到不同分组。
    """
    a, b = paragraphs(raw_text), paragraphs(proposed_text)
    sm = SequenceMatcher(None, a, b, autojunk=False)
    items, blocks, n = [], [], 0

    def add(kind: str, old: str, nw: str) -> int:
        nonlocal n
        n += 1
        items.append({"id": n, "kind": kind, "old": old, "new": nw, "accepted": None})
        blocks.append({"kind": "item", "item": n})
        return n

    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            blocks.append({"kind": "equal", "old": [i1, i2], "new": [j1, j2]})
        elif tag == "replace":
            lo, ln = i2 - i1, j2 - j1
            m = min(lo, ln)
            for k in range(m):                       # 逐段配对：一段一项，便于逐条裁定
                add("replace", a[i1 + k], b[j1 + k])
            for k in range(m, ln):                   # 多出来的新段 = 插入
                add("insert", "", b[j1 + k])
            for k in range(m, lo):                   # 多出来的旧段 = 删除
                add("delete", a[i1 + k], "")
        elif tag == "insert":
            add("insert", "", "\n\n".join(b[j1:j2]))
        elif tag == "delete":
            add("delete", "\n\n".join(a[i1:i2]), "")
    return _fold(items), blocks


def diff_items(raw_text: str, proposed_text: str) -> list[dict]:
    return _plan(raw_text, proposed_text)[0]


def compose(raw_text: str, proposed_text: str, meta: dict) -> str:
    """按 blocks 与裁定结果合成正文（accepted=True 采用模型改法）。

    一条都没采用（含"模型没改"）时**原样返回 raw** —— 连末尾换行都不动，
    保证"拒绝"的产物与原文逐字节一致。
    """
    items = {int(it["id"]): it for it in meta.get("items") or []}
    if not any(it.get("accepted") for it in items.values()):
        return raw_text
    a, b = paragraphs(raw_text), paragraphs(proposed_text)
    out = []
    for blk in meta.get("blocks") or []:
        if blk.get("kind") == "equal":
            i1, i2 = blk["old"]
            out.extend(a[i1:i2])
            continue
        it = items.get(int(blk.get("item")))
        if not it:
            continue
        acc = _accepted_of(items, it)
        if it["kind"] == "replace":
            out.append(it["new"] if acc else it["old"])
        elif it["kind"] == "insert":
            if acc:
                out.append(it["new"])
        elif it["kind"] == "delete":
            if not acc:
                out.append(it["old"])
    return "\n\n".join(x for x in out if x).strip() + "\n"


# ---------------------------------------------------------------- 存储

def _paths(chapter: int, root=None) -> tuple[Path, Path, Path, Path]:
    r = _root(root)
    return (r / RAW_REL / ("%02d.md" % chapter),
            r / PENDING_REL / ("%02d.md" % chapter),
            r / REVIEW_REL / ("%02d.json" % chapter),
            r / CHECKED_REL / ("%02d.md" % chapter))


def load(chapter: int, root=None) -> dict | None:
    _, _, meta_p, _ = _paths(chapter, root)
    if not meta_p.exists():
        return None
    try:
        return json.loads(meta_p.read_text(encoding="utf-8"))
    except Exception:                                          # noqa: BLE001
        return None


def save(meta: dict, root=None) -> None:
    _, _, meta_p, _ = _paths(int(meta["chapter"]), root)
    meta_p.parent.mkdir(parents=True, exist_ok=True)
    meta["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    meta_p.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")


#: 少于这么多“长句”时不下“整章重写”的结论（样本太小，任何比例都是噪音）。
#: 真机：正常章 66~100 句、重写章 218~235 句；夹具常见 1~4 句。
MIN_SENTENCES = 8


def rewrite_ratio(raw_text: str, proposed_text: str) -> dict:
    """量一量“这一稿到底是改句还是重写”。**确定性、零 token。**

    ## 为什么需要它（2026-11-29）

    真机《潮汐档案》第 03 章：raw 5967 汉字 → checked 2186（-63%），
    两稿里 >12 字的共同句子只有 **9 句**；而同一本书第 01 章正常改稿是 **85 句**。
    第 05 章同病（8 句 / -67%）。这两章不是“改得凶”，是**整章换成了另一版正文**
    （raw 里没有“阿澈”这个名字，checked 里有）。

    提示词层面已经改成“逐句修正、能少改一个字就少改一个字”，但**提示词拦不住模型**——
    这个项目的老教训：提示词里写着的规矩，产物照旧不遵守。所以判据必须落在代码里。

    ## 口径（两把尺，都要求“原文要留下大部分”）

    - `shared_ratio`：两稿共有的**长句**（>12 字）占 raw 长句的比例。重写版本会很低。
    - `char_ratio`：proposed / raw 的汉字数。重写往往伴随大幅缩水（03 章 0.37）。

    `verdict`：
      - `same`      —— 没有改动（共同句 ≈ 100%）
      - `revise`    —— 正常改稿
      - `suspect`   —— 改得偏多，但不至于整章换掉（允许过，但要留痕）
      - `rewrite`   —— **整章重写**（默认拒收，除非作者显式许可）
    """
    import re as _re

    def _sentences(t):
        return [s.strip() for s in _re.split(r"[。！？\n]", t or "") if len(s.strip()) > 12]

    s_raw = set(_sentences(raw_text))
    s_prop = set(_sentences(proposed_text))
    shared = len(s_raw & s_prop)
    shared_ratio = (shared / len(s_raw)) if s_raw else 1.0
    try:
        from utils.word_count import count_cn_words
        c_raw, c_prop = count_cn_words(raw_text), count_cn_words(proposed_text)
    except Exception:                                        # noqa: BLE001
        c_raw = len(_re.sub(r"\s+", "", raw_text or ""))
        c_prop = len(_re.sub(r"\s+", "", proposed_text or ""))
    char_ratio = (c_prop / c_raw) if c_raw else 1.0

    # 阈值（两把尺都要过）。取值依据是真机两条样本 + 一本正常书：
    #   正常改稿 01 章: shared=0.85+  char=1.00
    #   重写 03 章:      shared≈0.09  char=0.37
    #   重写 05 章:      shared≈0.08  char=0.32
    # 取 0.35 / 0.55 是为了给“确实要大幅精简”的合法场景留余量（比如砍掉整段废话），
    # 同时离两个重写样本（0.08~0.09）足够远。
    # 样本太小不下结论（2026-11-29，被既有用例当场抓到的一条脆弱性）：
    # 夹具/极短章可能只有 1~2 个长句，此时 shared_ratio 只可能是 0 / 0.5 / 1，
    # 拿它判“整章重写”等于拿一个 1/1 的样本否决别人 —— 那是噪音不是判据。
    # 真机样本：03 章 235 句、05 章 218 句，正常章 66~100 句。
    # 少于 MIN_SENTENCES 时一律按 char_ratio 单独判（它不依赖句子数）。
    if len(s_raw) < MIN_SENTENCES:
        if 0.95 <= char_ratio <= 1.05:
            verdict = "same"
        elif char_ratio >= 0.55:
            verdict = "revise"
        else:
            verdict = "suspect"
    elif shared_ratio >= 0.98 and 0.95 <= char_ratio <= 1.05:
        verdict = "same"
    elif shared_ratio >= 0.55 and char_ratio >= 0.75:
        verdict = "revise"
    elif shared_ratio >= 0.35 and char_ratio >= 0.55:
        verdict = "suspect"
    else:
        verdict = "rewrite"
    return {
        "shared_sentences": shared,
        "raw_sentences": len(s_raw),
        "shared_ratio": round(shared_ratio, 3),
        "char_ratio": round(char_ratio, 3),
        "raw_chars": c_raw,
        "proposed_chars": c_prop,
        "verdict": verdict,
    }


def write_proposal(chapter: int, root=None, allow_rewrite: bool = False) -> dict:
    """把暂存稿与 raw 对比，落一条裁定记录。返回 meta。

    没有暂存稿 → 视为"模型没产出"，抛 FileNotFoundError（调用方按失败处理）。

    2026-11-29：多一道**整章重写**判据（`rewrite_ratio`）。默认不允许整章重写 ——
    作者原话“重写长章必须仅当用户许可才能写，默认不整章重写”。
    判定为 `rewrite` 时该章**不合成**（status=blocked），除非 meta 里带上
    `allow_rewrite: true`（由调用方在作者确认后显式传入）。
    """
    raw_p, pending_p, _, _ = _paths(chapter, root)
    raw = raw_p.read_text(encoding="utf-8")
    prop = pending_p.read_text(encoding="utf-8")
    items, blocks = _plan(raw, prop)
    rw = rewrite_ratio(raw, prop)
    meta = {
        "chapter": chapter,
        "raw_sha": _sha(raw),
        "proposed_sha": _sha(prop),
        "proposed_path": str(pending_p),
        "status": "ready" if items else "noop",
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "items": items,
        "blocks": blocks,
        "rewrite": rw,
    }
    if rw["verdict"] == "rewrite" and not allow_rewrite:
        # 整章重写：不合成，等作者点头。
        # 为什么 status 用 blocked 而不是直接抛：模型产物要留着给人看
        # （作者可能真想采用这一版），但绝不能让它在没人签字的情况下变成成品。
        meta["status"] = "blocked"
        meta["blocked_reason"] = (
            "这一稿是**整章重写**，不是逐句修正（与原文共同句子 %d/%d，字数比 %.0f%%）。"
            "默认不采用：请在前一步把这一章退回阶段 4 重新写，或在界面上明确许可采用这一版。"
            % (rw["shared_sentences"], rw["raw_sentences"], rw["char_ratio"] * 100))
    save(meta, root)
    return meta


def decide(chapter: int, decisions: dict[int, bool], root=None):
    """写入裁定。decisions = {item_id: True/False}。返回 (ok, msg, meta)。"""
    meta = load(chapter, root)
    if not meta:
        return False, "没有待裁定的改稿（第 %d 章）" % chapter, None
    if meta.get("status") == "blocked":
        # 整章重写被拦下（2026-11-29）：不许绕过 apply 直接合成。
        # 作者要采用这一版，走 allow_rewrite 重新落一次裁定记录，
        # 不能在“已经拦下来了”之后靠调 apply 硬合。
        return False, (meta.get("blocked_reason") or "这一稿被拦下了（整章重写）"), None
    if meta.get("status") == "stale":
        return False, "第 %d 章的稿子在裁定期间变过（stale），先重新生成裁定项" % chapter, meta
    by_id = {int(it["id"]): it for it in meta.get("items") or []}
    live = actionable(meta)
    for k, v in decisions.items():
        item = by_id.get(int(k))
        if item is None:
            return False, "裁定项不存在：%s（本章只有 %s 项）" % (k, sorted(by_id)), meta
        if not isinstance(v, bool):
            return False, "裁定值必须是 true/false", meta
        if item.get("folded_into"):
            host = int(item["folded_into"])
            return False, ("第 %d 处只改了标点/空白，已并入第 %d 处；改判请定第 %d 处"
                           % (int(k), host, host)), meta
    for it in meta["items"]:
        if int(it["id"]) in {int(k) for k in decisions}:
            it["accepted"] = bool(decisions[int(it["id"])])
    meta["status"] = ("decided" if all(it.get("accepted") is not None for it in live)
                      else "pending")
    if meta["status"] == "pending" and not meta["items"]:
        meta["status"] = "noop"
    save(meta, root)
    left = [it["id"] for it in live if it.get("accepted") is None]
    return True, ("已记 %d 项；还剩 %d 项未定" % (len(decisions), len(left)) if left
                  else "本章裁定完成，可以合成"), meta


def apply_chapter(chapter: int, root=None):
    """合成 `checked/NN.md`。要求全部裁定完成且稿子未变。返回 (ok, msg, path)。"""
    raw_p, pending_p, _, checked_p = _paths(chapter, root)
    meta = load(chapter, root)
    if not meta:
        return False, "没有裁定记录（第 %d 章）" % chapter, None
    if meta.get("status") == "approved":
        return True, "第 %d 章已合成过（幂等）" % chapter, checked_p
    if meta.get("status") == "blocked":
        # 整章重写被拦下（2026-11-29）：**不许绕过 apply 硬合**。
        # 要采用这一版，得作者明确许可后重新落一次裁定记录（allow_rewrite=True），
        # 而不是在门已经关上的情况下从旁边撬开。
        return False, (meta.get("blocked_reason")
                       or "这一稿被拦下了（整章重写），等作者许可"), None
    if meta.get("status") == "stale":
        return False, "第 %d 章的稿子变过（stale），不能拿旧裁定合成" % chapter, None
    if any(it.get("accepted") is None for it in actionable(meta)):
        left = [it["id"] for it in actionable(meta) if it.get("accepted") is None]
        return False, "第 %d 章还有 %d 项未裁定：%s" % (chapter, len(left), left), None
    if not raw_p.exists():
        return False, "缺 raw 原文：%s" % raw_p.as_posix(), None
    if not pending_p.exists():
        return False, "缺暂存改稿：%s" % pending_p.as_posix(), None

    raw = raw_p.read_text(encoding="utf-8")
    prop = pending_p.read_text(encoding="utf-8")
    if _sha(raw) != meta.get("raw_sha"):
        meta["status"] = "stale"
        save(meta, root)
        return False, "第 %d 章 raw 在裁定后变过（stale）" % chapter, None
    text = compose(raw, prop, meta)
    checked_p.parent.mkdir(parents=True, exist_ok=True)
    checked_p.write_text(text, encoding="utf-8")
    meta["status"] = "approved"
    meta["applied_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    meta["applied_sha"] = _sha(text)
    save(meta, root)
    return True, "第 %d 章已合成 → %s" % (chapter, checked_p.as_posix()), checked_p


def list_all(root=None) -> list[dict]:
    r = _root(root)
    d = r / REVIEW_REL
    out = []
    if not d.exists():
        return out
    for p in sorted(d.glob("*.json")):
        try:
            m = json.loads(p.read_text(encoding="utf-8"))
        except Exception:                                      # noqa: BLE001
            continue
        items = m.get("items") or []
        live = actionable(items)
        out.append({
            "chapter": m.get("chapter"),
            "status": m.get("status"),
            "items": len(live),
            "decided": sum(1 for it in live if it.get("accepted") is not None),
            "pending": [it["id"] for it in live if it.get("accepted") is None],
            "folded": len(items) - len(live),
        })
    return out


def pending_chapters(root=None) -> list[int]:
    return [x["chapter"] for x in list_all(root)
            if x["status"] in ("pending", "ready")]


def apply_all(root=None) -> tuple[int, list[str]]:
    done, msgs = 0, []
    for x in list_all(root):
        if x["status"] in ("pending", "ready", "decided", "noop"):
            ok, msg, _ = apply_chapter(int(x["chapter"]), root)
            msgs.append(msg)
            if ok:
                done += 1
    return done, msgs


# ---------------------------------------------------------------- CLI

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="stage5 改稿裁定闸")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_list = sub.add_parser("list")
    p_list.add_argument("--json", action="store_true")
    p_show = sub.add_parser("show")
    p_show.add_argument("chapter", type=int)
    p_acc = sub.add_parser("accept")
    p_acc.add_argument("chapter", type=int)
    p_acc.add_argument("--all", action="store_true", help="全部采用模型的改法")
    p_acc.add_argument("--reject-all", action="store_true", help="全部不采用（保留 raw）")
    p_acc.add_argument("--item", type=int, action="append", default=[],
                       help="只采用这些项（可重复）")
    p_ap = sub.add_parser("apply")
    p_ap.add_argument("chapter", type=int, nargs="?")
    p_ap.add_argument("--all", action="store_true")
    args = ap.parse_args(argv)

    if args.cmd == "list":
        rows = list_all()
        if args.json:
            print(json.dumps(rows, ensure_ascii=False, indent=2))
        else:
            if not rows:
                print("[gate] 没有待裁定的改稿")
            for x in rows:
                print("  第 %2d 章  %-8s  %d/%d 项已定%s"
                      % (x["chapter"], x["status"], x["decided"], x["items"],
                         ("  未定：" + str(x["pending"])) if x["pending"] else ""))
        return 0

    if args.cmd == "show":
        meta = load(args.chapter)
        if not meta:
            print("[gate] 第 %d 章没有裁定记录" % args.chapter)
            return 1
        print("第 %d 章 · %s · raw=%s" % (meta["chapter"], meta["status"], meta["raw_sha"]))
        by_id = {int(it["id"]): it for it in meta["items"]}
        for it in meta["items"]:
            if it.get("folded_into"):
                host = by_id.get(int(it["folded_into"])) or {}
                eff = _accepted_of(by_id, it)
                mark = {True: "采用", False: "不采用", None: "未定"}[eff]
                print("\n[%d] %s · 只改标点/空白 · 并入第 %d 处（跟它走：%s）"
                      % (it["id"], it["kind"], host.get("id", 0), mark))
            else:
                mark = {True: "采用", False: "不采用", None: "未定"}[it.get("accepted")]
                print("\n[%d] %s · %s" % (it["id"], it["kind"], mark))
            if it.get("old"):
                print("  − " + it["old"].replace("\n", "\n    ")[:400])
            if it.get("new"):
                print("  + " + it["new"].replace("\n", "\n    ")[:400])
        return 0

    if args.cmd == "accept":
        meta = load(args.chapter)
        if not meta:
            print("[gate] 第 %d 章没有裁定记录" % args.chapter)
            return 1
        ids = [it["id"] for it in actionable(meta)]
        if args.all:
            dec = {i: True for i in ids}
        elif args.reject_all:
            dec = {i: False for i in ids}
        elif args.item:
            dec = {i: True for i in ids if i in set(args.item)}
            dec.update({i: False for i in ids if i not in set(args.item)})
        else:
            print("[gate] 需要 --all / --reject-all / --item N")
            return 2
        ok, msg, _ = decide(args.chapter, dec)
        print(("[gate] " if ok else "[gate] 失败：") + msg)
        return 0 if ok else 1

    if args.cmd == "apply":
        if args.all:
            n, msgs = apply_all()
            for m in msgs:
                print("[gate] " + m)
            print("[gate] 合成 %d 章" % n)
            return 0
        if args.chapter is None:
            print("[gate] 需要章号或 --all")
            return 2
        ok, msg, _ = apply_chapter(args.chapter)
        print(("[gate] " if ok else "[gate] 失败：") + msg)
        return 0 if ok else 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
