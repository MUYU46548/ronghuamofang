# -*- coding: utf-8 -*-
"""批评地图（critique map）：IBIS 骨架 + ADR 生命周期。独立模块，不接主流程。

## 为什么是这个形状（2026-12-12 调研结论）

前一版 `critique_spiral.py` 是自造的 scope+level 平铺结构，对照既有范式有三个硬伤：

1. 没有 `issue` 层 —— 表达不了"问题升级"（从"这个词不对"到"这一章的功能就不该存在"）。
2. 推翻只有单向引用 —— 读者会把已经作废的结论当成现行核心（真缺陷，不是风格问题）。
3. 没有"部分推翻" —— 只能全盘否定。

所以骨架用 **IBIS**（issue → position → argument(pro/con)，issue 可嵌套），
生命周期用 **ADR**（status 机 + supersedes/superseded_by 双向链接 + 旧记录不改写）。

## 与既有范例的差异（移植时改的两处）

- 单位是**文本决策**：position 可钉在 `chapter` / `term` / `anchor{quote,para_hash}` 上。
- **单人作者**：不设评审委员会；`accepted/rejected` 必须由 `by="author"` 签，
  AI 只能提 position、写 argument。收敛由人签字，系统只交证据（`evidence()` 明确标注不是结论）。

## 数据形状（本模块定义，append-only，不假设任何外部格式）

    data/critique/nodes.jsonl     一行一个事件，只追加

    {"id": "n-20261212-223000-a1b2c3", "type": "issue",
     "text": "这章结尾该怎么收", "depth": "structure", "parent": "",
     "scope": "chapter", "chapter": 6, "term": "",
     "anchor": {"quote": "", "para_hash": ""}, "by": "author", "at": "..."}

    {"id": "n-...", "type": "position", "text": "结尾删掉点题段，只留物象",
     "issue": "<issue id>", "scope": "...", "chapter": 6, ...}

    {"id": "n-...", "type": "argument", "text": "它在替读者算账：26 次选择",
     "position": "<position id>", "stance": "con", "by": "author", "at": "..."}

    {"id": "e-...", "type": "status", "target": "<position id>",
     "status": "accepted", "by": "author", "at": "..."}

状态事件让"旧记录只改状态、不改内容"成为可能：节点行永不改写，状态靠事件重放。

用法：

    python -m utils.critique_map --root . say "这章结尾在替读者算账" --depth structure --chapter 6
    python -m utils.critique_map --root . propose <issue> "删掉点题段，只留物象"
    python -m utils.critique_map --root . argue <position> "删掉之后那段重量回来了" --stance pro
    python -m utils.critique_map --root . decide <position> accepted
    python -m utils.critique_map --root . settled
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import tempfile
import time
import uuid
import zipfile
from pathlib import Path

REL_PATH = Path("data") / "critique" / "nodes.jsonl"

NODE_TYPES = ("issue", "position", "argument")
DEPTHS = ("root", "structure", "surface")
POSITION_STATUS = ("open", "accepted", "rejected", "superseded", "amended")
STANCES = ("pro", "con")

DEPTH_LABELS = {"root": "根基", "structure": "结构", "surface": "表层"}
STATUS_LABELS = {
    "open": "待定", "accepted": "已定", "rejected": "已否",
    "superseded": "已被取代", "amended": "部分被修订",
}


# ---------------------------------------------------------------- 基础
def path_of(root="."):
    return Path(root) / REL_PATH


def _book_ok(node, book):
    """这本书的账才进注入 —— anchor.book 为空的旧数据视作当前账（迁移兼容）。"""
    if not book:
        return True
    b = str((node.get("anchor") or {}).get("book") or "").strip()
    return (not b) or b == str(book).strip()


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _append(root, obj):
    p = path_of(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")
    return obj


def _nid(kind, text):
    """内容 + 时间 + 随机段。不带随机段时，同一秒写两条相同文本会撞 id，后一条吞掉前一条。"""
    h = hashlib.sha1(("%s|%s|%s" % (kind, text, _now())).encode("utf-8")).hexdigest()[:4]
    return "n-%s-%s%s" % (time.strftime("%Y%m%d-%H%M%S"), h, uuid.uuid4().hex[:2])


def _eid():
    h = hashlib.sha1(str(time.time()).encode("utf-8")).hexdigest()[:6]
    return "e-%s-%s" % (time.strftime("%Y%m%d-%H%M%S"), h)


def _clean(text, field):
    s = str(text or "").strip()
    if not s:
        raise ValueError("%s 不能为空" % field)
    return s


def _anchor(chapter, term, quote="", para_hash="", book=""):
    return {
        "book": str(book or "").strip(),
        "chapter": int(chapter) if chapter not in (None, "") else None,
        "term": str(term or "").strip(),
        "quote": str(quote or "").strip(),
        "para_hash": str(para_hash or "").strip(),
    }


# ---------------------------------------------------------------- 读与状态重放
def load(root="."):
    """读事件流并重放出节点状态。返回 (nodes, broken)。

    节点 = 原样的事件内容（不改写）；
    `status` / `superseded_by` / `amended_by` / `issue_status` 由状态事件重放得到。
    """
    p = path_of(root)
    if not p.exists():
        return {}, []
    nodes, events, broken = {}, [], []
    for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
        s = line.strip()
        if not s:
            continue
        try:
            obj = json.loads(s)
        except ValueError:
            broken.append((i, "不是合法 JSON"))
            continue
        if not isinstance(obj, dict) or not obj.get("type"):
            broken.append((i, "缺 type"))
            continue
        if obj["type"] in ("status", "retract", "patch"):
            events.append(obj)
            continue
        if obj["type"] not in NODE_TYPES:
            broken.append((i, "未知节点类型：%s" % obj["type"]))
            continue
        obj.setdefault("status", "open")
        obj["_seq"] = i  # 行号：同一秒写入的靠它定先后（只在内存里，不写回文件）
        nodes[obj["id"]] = obj

    for ev in events:
        n = nodes.get(str(ev.get("target")))
        if not n:
            continue
        st = str(ev.get("status") or "")
        if n["type"] == "position" and st in POSITION_STATUS:
            n["status"] = st
        elif n["type"] == "issue" and st in ("open", "settled"):
            n["status"] = st
        if ev.get("superseded_by"):
            n["superseded_by"] = list(ev["superseded_by"])
        if ev.get("supersedes"):
            n["supersedes"] = list(ev["supersedes"])
        if ev.get("amended_by"):
            n["amended_by"] = list(ev["amended_by"])
        if ev.get("type") == "patch":
            if ev.get("issue"):
                n["issue"] = str(ev["issue"])
            if ev.get("archived"):
                n["archived"] = True
            if ev.get("quote") is not None:
                n.setdefault("anchor", {})["quote"] = str(ev["quote"])
            if ev.get("chapter") is not None:
                n.setdefault("anchor", {})["chapter"] = ev["chapter"]
        if ev.get("clear_links"):
            for k in ("superseded_by", "supersedes", "amended_by"):
                n.pop(k, None)

    for ev in events:
        if ev.get("type") == "retract":
            nodes.pop(str(ev.get("target")), None)
    return nodes, broken


# ---------------------------------------------------------------- 写
def say(root=".", text="", *, depth="surface", scope="book", chapter=None,
        term="", quote="", para_hash="", parent="", by="author", book=""):
    """作者一句话录入 —— 只建 issue，不假装自动归位。

    作者的"这处不对"本身就是一个待回答的问题；position 由后续 propose 补。
    """
    if depth not in DEPTHS:
        raise ValueError("depth 只能是 %s" % " / ".join(DEPTHS))
    if scope == "term" and not str(term or "").strip():
        raise ValueError("scope=term 时必须给 term")
    if scope in ("chapter", "term") and chapter in (None, ""):
        raise ValueError("scope=%s 时必须给 chapter" % scope)
    nodes, _ = load(root)
    if parent and (parent not in nodes or nodes[parent]["type"] != "issue"):
        raise ValueError("parent 必须是一个已存在的 issue")
    obj = {
        "id": _nid("issue", text), "type": "issue",
        "text": _clean(text, "issue 文本"),
        "depth": depth, "parent": str(parent or ""),
        "scope": scope, "status": "open", "by": str(by or "author"),
        "anchor": _anchor(chapter, term, quote, para_hash, book),
        "at": _now(),
    }
    return _append(root, obj)


def propose(root=".", issue="", text="", *, scope=None, chapter=None, term="",
            quote="", para_hash="", by="ai"):
    """给某个 issue 提一个候选写法（position）。"""
    nodes, _ = load(root)
    if issue not in nodes or nodes[issue]["type"] != "issue":
        raise ValueError("position 必须挂在已存在的 issue 上：%s" % issue)
    iss = nodes[issue]
    a = iss.get("anchor") or {}
    obj = {
        "id": _nid("position", text), "type": "position",
        "text": _clean(text, "position 文本"), "issue": issue, "status": "open",
        "scope": scope or iss.get("scope") or "book",
        "by": str(by or "ai"), "supersedes": [],
        "anchor": _anchor(chapter if chapter not in (None, "") else a.get("chapter"),
                          term or a.get("term"), quote or a.get("quote"),
                          para_hash or a.get("para_hash"),
                          a.get("book") or ""),
        "at": _now(),
    }
    return _append(root, obj)


def argue(root=".", position="", text="", *, stance="con", by="author"):
    """给 position 写一条论证。IBIS 规则：argument 只能挂 position，不能挂 issue。"""
    if stance not in STANCES:
        raise ValueError("stance 只能是 pro / con")
    nodes, _ = load(root)
    if position not in nodes or nodes[position]["type"] != "position":
        raise ValueError("argument 只能挂在已存在的 position 上：%s" % position)
    obj = {
        "id": _nid("argument", text), "type": "argument",
        "text": _clean(text, "论证文本"), "position": position,
        "stance": stance, "by": str(by or "author"), "at": _now(),
    }
    return _append(root, obj)


def decide(root=".", position="", status="", *, by="", note=""):
    """给 position 定状态。**accepted / rejected 只能由作者签**（ADR 的 accepted 是人的决定）。"""
    if status not in POSITION_STATUS:
        raise ValueError("status 只能是 %s" % " / ".join(POSITION_STATUS))
    if status == "superseded":
        raise ValueError("superseded 只能由 supersede() 写 —— 必须有双向链接，不能绕过作者签字")
    if str(by or "") != "author":
        raise ValueError("状态变更只能由作者：%s 需要 by=author" % status)
    nodes, _ = load(root)
    if position not in nodes or nodes[position]["type"] != "position":
        raise ValueError("找不到 position：%s" % position)
    ev = {"id": _eid(), "type": "status", "target": position,
          "status": status, "by": by, "at": _now()}
    if note:
        ev["note"] = str(note)
    return _append(root, ev)


def supersede(root=".", old="", new="", *, by="author"):
    """新 position 取代旧的：两头都写（ADR 的双向链接），且必须由作者签。"""
    if str(by or "") != "author":
        raise ValueError("取代关系要作者签")
    nodes, _ = load(root)
    for pid, label in ((old, "旧 position"), (new, "新 position")):
        if pid not in nodes or nodes[pid]["type"] != "position":
            raise ValueError("%s不存在：%s" % (label, pid))
    if nodes[old].get("issue") != nodes[new].get("issue"):
        raise ValueError("取代只能发生在同一个 issue 下")
    gid = _eid()
    _append(root, {"id": _eid(), "gid": gid, "type": "status", "target": old,
                   "status": "superseded", "superseded_by": [new],
                   "by": by, "at": _now()})
    return _append(root, {"id": _eid(), "gid": gid, "type": "status", "target": new,
                          "supersedes": [old], "by": by, "at": _now()})


def settle_issue(root=".", issue="", *, by="author"):
    """结案一个问题 —— 同样只能作者点。"""
    if str(by or "") != "author":
        raise ValueError("结案只能由作者")
    nodes, _ = load(root)
    if issue not in nodes or nodes[issue]["type"] != "issue":
        raise ValueError("找不到 issue：%s" % issue)
    return _append(root, {"id": _eid(), "type": "status", "target": issue,
                          "status": "settled", "by": by, "at": _now()})


def revise(root=".", position="", text="", *, quote="", by="author"):
    """改一条写法：新建一条，旧的标 superseded，双向连起来。

    旧的是现行（accepted）时，新的保持 open，等作者再点一次定为现行 ——
    改稿不等于自动拍板。
    """
    if str(by or "") != "author":
        raise ValueError("改写只能由作者")
    nodes, _ = load(root)
    old = nodes.get(position)
    if not old or old.get("type") != "position":
        raise ValueError("找不到这条写法：%s" % position)
    a = old.get("anchor") or {}
    new = propose(root, str(old.get("issue")), text,
                  quote=quote or a.get("quote") or "", by=by)
    supersede(root, position, new["id"], by=by)
    return new


def versions(root=".", position=""):
    """一条写法的版本链：顺着 supersedes 往回追，返回从旧到新。"""
    nodes, _ = load(root)
    cur = nodes.get(position)
    if not cur:
        return []
    chain, seen = [], set()
    while cur and cur["id"] not in seen:
        seen.add(cur["id"])
        chain.append({"id": cur["id"], "text": cur.get("text"),
                      "status": cur.get("status"), "at": cur.get("at")})
        prev = cur.get("supersedes") or []
        cur = nodes.get(prev[0]) if prev else None
    chain.reverse()
    return chain


def settle_many(root=".", issues=None, *, by="author"):
    """一次结案多个问题（前端"结案本页"用）。跳过已结的，返回实际结了几个。"""
    if str(by or "") != "author":
        raise ValueError("结案只能由作者")
    nodes, _ = load(root)
    done = 0
    for iid in (issues or []):
        n = nodes.get(str(iid))
        if n and n.get("type") == "issue" and n.get("status") != "settled":
            settle_issue(root, str(iid), by=by)
            done += 1
    return {"settled": done}


def reopen(root=".", issue="", *, by="author", reason=""):
    """把已结案的 issue 重新打开。作者的判断会变，账要跟得上；只能作者点。"""
    if str(by or "") != "author":
        raise ValueError("重开只能由作者")
    nodes, _ = load(root)
    if issue not in nodes or nodes[issue]["type"] != "issue":
        raise ValueError("找不到 issue：%s" % issue)
    ev = {"id": _eid(), "type": "status", "target": issue, "status": "open",
          "by": by, "at": _now()}
    if reason:
        ev["note"] = str(reason)
    return _append(root, ev)


def amend(root=".", old="", new="", *, by="author"):
    """部分被修订：旧的仍是已定，但标注被哪条修订（ADR 的 amended）。"""
    if str(by or "") != "author":
        raise ValueError("修订标注要作者签")
    nodes, _ = load(root)
    if old not in nodes or new not in nodes:
        raise ValueError("old / new 必须都是已存在的 position")
    return _append(root, {"id": _eid(), "type": "status", "target": old,
                          "status": "amended", "amended_by": [new],
                          "by": by, "at": _now()})


# ---------------------------------------------------------------- 视图
def _version_count(pos, nodes):
    """这条写法是第几版：沿 supersedes 往回追，成环或断链就停。"""
    n, seen, cur = 1, {pos["id"]}, pos
    while True:
        prev = cur.get("supersedes") or []
        if not prev or prev[0] in seen or prev[0] not in nodes:
            return n
        seen.add(prev[0])
        cur = nodes[prev[0]]
        n += 1


def tree(root=".", include_archived=False):
    """issue -> positions -> arguments，供前端画 issue map。

    归档只影响"还看不看得到"，不影响账：节点仍在文件里，`include_archived=True` 能看到。
    """
    nodes, _ = load(root)
    issues = [n for n in nodes.values() if n["type"] == "issue"
              and (include_archived or not n.get("archived"))]
    issues.sort(key=lambda x: (x.get("at") or ""))
    out = []
    for iss in issues:
        poss = [n for n in nodes.values()
                if n["type"] == "position" and n.get("issue") == iss["id"]]
        poss.sort(key=lambda x: (x.get("at") or ""))
        for p in poss:
            p["version"] = _version_count(p, nodes)
            p["arguments"] = sorted(
                [n for n in nodes.values()
                 if n["type"] == "argument" and n.get("position") == p["id"]],
                key=lambda x: (x.get("at") or ""))
        iss["positions"] = poss
        out.append(iss)
    return out


def settled(root="."):
    """已定且未被取代的 position —— 作者点头过的核心，不是算法推出来的。"""
    nodes, _ = load(root)
    rows = [n for n in nodes.values()
            if n["type"] == "position" and n.get("status") == "accepted"
            and not n.get("superseded_by")]
    rows.sort(key=lambda x: (x.get("at") or ""))
    return rows


def open_issues(root="."):
    nodes, _ = load(root)
    return sorted([n for n in nodes.values()
                   if n["type"] == "issue" and n.get("status") != "settled"],
                  key=lambda x: (x.get("at") or ""))


def banned_terms(root="."):
    """词级禁用：scope=term 的 issue 下，状态为 rejected 的 position。"""
    nodes, _ = load(root)
    out = []
    for p in nodes.values():
        if p["type"] != "position" or p.get("status") != "rejected":
            continue
        a = p.get("anchor") or {}
        if not a.get("term"):
            continue
        args = [n for n in nodes.values()
                if n["type"] == "argument" and n.get("position") == p["id"]
                and n.get("stance") == "con"]
        out.append({"term": a["term"], "chapter": a.get("chapter"),
                    "why": [x["text"] for x in args] or [p["text"]],
                    "position": p["id"]})
    out.sort(key=lambda x: str(x.get("chapter") or ""))
    return out


def list_chapters(root=".", books_dir=None):
    """列出每本书有哪些章（取 refined / checked / raw 里出现过的章号，去重排序）。"""
    out = []
    books = Path(books_dir) if books_dir else (Path(root) / "data" / "books")
    if not books.is_dir():
        return out
    for b in sorted(books.iterdir()):
        if not b.is_dir() or b.name.startswith("_"):
            continue
        chd = b / "chapters"
        if not chd.is_dir():
            continue
        seen, nums = set(), []
        for layer in ("refined", "checked", "raw"):
            d = chd / layer
            if not d.is_dir():
                continue
            for f in sorted(d.glob("*.md")):
                key = f.stem
                if key in seen:
                    continue
                seen.add(key)
                nums.append(int(key) if key.isdigit() else key)
        for n in sorted(nums, key=lambda x: (isinstance(x, str), x)):
            out.append({"book": b.name, "chapter": n})
    return out


def undo(root=".", *, by="author"):
    """撤销最后一次还生效的操作。只追加反向事件，历史行一律不改。

    - 新增的节点 -> retract（视图里消失，原行仍在文件里）
    - 状态变更 -> 恢复该 target 的上一个状态，并清掉取代链接
    - supersede 的两条共用 gid，一次撤干净，不留半截
    """
    if str(by or "") != "author":
        raise ValueError("撤销只能由作者")
    p = path_of(root)
    if not p.exists():
        raise ValueError("账是空的")
    objs = []
    for line in p.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if s:
            try:
                objs.append(json.loads(s))
            except ValueError:
                continue
    done = {o.get("undo_of") for o in objs if o.get("undo_of")}
    for i in range(len(objs) - 1, -1, -1):
        o = objs[i]
        if o.get("type") in ("retract",) or o.get("undo_of"):
            continue
        if o.get("id") in done:
            continue
        gid = o.get("gid") or o.get("id")
        group = [(j, x) for j, x in enumerate(objs)
                 if (x.get("gid") or x.get("id")) == gid and x.get("id") not in done
                 and x.get("type") not in ("retract",)]
        if len(group) <= 1:
            # 旧数据没写 gid：按双向引用把那一对找回来，不然只回滚一半
            links = set(o.get("superseded_by") or []) | set(o.get("supersedes") or [])
            if o.get("target"):
                links.add(str(o["target"]))
            if links:
                group = [(j, x) for j, x in enumerate(objs)
                         if x.get("type") == "status" and x.get("id") not in done
                         and (str(x.get("target")) in links
                              or set(x.get("superseded_by") or []) & links
                              or set(x.get("supersedes") or []) & links)]
        if not group:
            continue
        undone = []
        for j, ev in group:
            tgt = str(ev.get("target") or ev.get("id"))
            if ev.get("type") in NODE_TYPES:
                _append(root, {"id": _eid(), "type": "retract", "target": tgt,
                               "undo_of": ev.get("id"), "by": by, "at": _now()})
                undone.append("撤回新增：%s" % _clip(ev.get("text"), 30))
            else:
                prev = (_prev_status(objs, tgt, j)
                        or _init_status(objs, tgt) or "open")
                _append(root, {"id": _eid(), "type": "status", "target": tgt,
                               "status": prev, "clear_links": True,
                               "undo_of": ev.get("id"), "by": by, "at": _now()})
                undone.append("状态回到 %s：%s" % (prev, tgt))
        return {"ok": True, "undone": undone}
    raise ValueError("没有可撤销的操作")


def _init_status(objs, target):
    """节点第一次写入时的 status（迁移数据把 accepted 写在节点上，没有 status 事件）。"""
    for x in objs:
        if x.get("type") in NODE_TYPES and str(x.get("id")) == str(target):
            return x.get("status") or "open"
    return None


def _prev_status(objs, target, before):
    for x in reversed(objs[:before]):
        if x.get("type") == "status" and str(x.get("target")) == str(target):
            st = str(x.get("status") or "")
            if st in POSITION_STATUS or st in ("open", "settled"):
                return st
    return None


def requote(root=".", position="", quote="", chapter=None, *, by="author"):
    """换一条写法的原文锚点。改稿后原句找不到了，就用这个重新钉一次。"""
    if str(by or "") != "author":
        raise ValueError("换锚点要作者签")
    nodes, _ = load(root)
    if position not in nodes or nodes[position]["type"] != "position":
        raise ValueError("找不到这条写法：%s" % position)
    q = str(quote or "").strip()
    if not q:
        raise ValueError("原文不能为空")
    ev = {"id": _eid(), "type": "patch", "target": position, "quote": q,
          "by": by, "at": _now()}
    if chapter not in (None, ""):
        ev["chapter"] = int(chapter)
    return _append(root, ev)


def archive(root=".", issue="", *, by="author"):
    """把一个已结案的问题从常用视图里收起。追加 patch 事件，历史行不动。"""
    if str(by or "") != "author":
        raise ValueError("归档要作者签")
    nodes, _ = load(root)
    if issue not in nodes or nodes[issue]["type"] != "issue":
        raise ValueError("找不到这个问题：%s" % issue)
    return _append(root, {"id": _eid(), "type": "patch", "target": issue,
                          "archived": True, "by": by, "at": _now()})


def archive_plan(root=".", idle_days=90):
    """哪些已结案的问题可以收起来：最后动作早于 idle_days 天。只给建议。"""
    nodes, _ = load(root)
    now = time.time()
    out = []
    for n in nodes.values():
        if n["type"] != "issue" or n.get("status") != "settled" or n.get("archived"):
            continue
        last = n.get("at") or ""
        for x in nodes.values():
            if x.get("id") == n["id"] or x.get("issue") == n["id"]:
                last = max(last, x.get("at") or "")
        try:
            t0 = time.mktime(time.strptime(last, "%Y-%m-%dT%H:%M:%S"))
        except ValueError:
            t0 = 0
        days = int((now - t0) // 86400) if t0 else 9999
        if days >= idle_days:
            out.append({"issue": n["id"], "text": _clip(n["text"], 40),
                        "last": last, "idle_days": days})
    out.sort(key=lambda x: -x["idle_days"])
    return out


def archive_all_due(root=".", idle_days=90, *, by="author"):
    """把到期的已结案问题一次收起。只对 archive_plan 列出的那些动手。"""
    if str(by or "") != "author":
        raise ValueError("收起要作者签")
    rows = archive_plan(root, idle_days)
    for r in rows:
        archive(root, r["issue"], by=by)
    return {"archived": [r["issue"] for r in rows]}


def signature(root="."):
    """账文件的指纹（大小 + 修改时间）。页面靠它判断账有没有被别人改过。"""
    p = path_of(root)
    if not p.exists():
        return {"sig": "empty", "size": 0}
    st = p.stat()
    return {"sig": "%d-%d" % (st.st_size, st.st_mtime_ns), "size": st.st_size}


def by_chapter(root="."):
    """按书 / 章统计：几问、几定、几未决。只读。"""
    rows = tree(root)
    buckets = {}
    for iss in rows:
        a = iss.get("anchor") or {}
        key = (a.get("book") or "未标书", a.get("chapter"))
        b = buckets.setdefault(key, {"book": key[0], "chapter": key[1],
                                     "issues": 0, "accepted": 0, "open": 0})
        b["issues"] += 1
        for pos in iss.get("positions") or []:
            if pos.get("status") == "accepted" and not pos.get("superseded_by"):
                b["accepted"] += 1
            b["open"] += 1 if pos.get("status") == "open" else 0
    out = list(buckets.values())
    out.sort(key=lambda x: (str(x["book"]), x["chapter"] if isinstance(x["chapter"], int) else 999))
    return out


def doctor(root="."):
    """自检：账里有没有结构性毛病。只读，不改任何东西。

    查：孤儿引用、同一问题多条现行、坏行、取代链接必须双向、
    变更事件必须带作者签字（migrate 迁移事件除外）。
    """
    nodes, broken = load(root)
    issues = {n["id"] for n in nodes.values() if n["type"] == "issue"}
    positions = {n["id"] for n in nodes.values() if n["type"] == "position"}
    problems = []
    for n in nodes.values():
        if n["type"] == "position" and n.get("issue") not in issues:
            problems.append({"kind": "孤儿写法", "target": n["id"],
                             "detail": "挂的问题不存在：%s" % n.get("issue")})
        elif n["type"] == "argument" and n.get("position") not in positions:
            problems.append({"kind": "孤儿论证", "target": n["id"],
                             "detail": "挂的写法不存在：%s" % n.get("position")})
        elif n["type"] == "issue" and n.get("parent") and n["parent"] not in issues:
            problems.append({"kind": "孤儿子问题", "target": n["id"],
                             "detail": "父问题不存在：%s" % n["parent"]})

    by_issue = {}
    for n in nodes.values():
        if (n["type"] == "position" and n.get("status") == "accepted"
                and not n.get("superseded_by")):
            by_issue.setdefault(str(n.get("issue")), []).append(n["id"])
    for iid, pids in by_issue.items():
        if len(pids) > 1:
            problems.append({"kind": "多条现行", "target": iid, "ids": pids,
                             "detail": "同一问题下有 %d 条现行：%s" % (len(pids), "、".join(pids))})

    # 取代是双向链接（ADR）：旧 superseded_by -> 新，新 supersedes -> 旧。
    # 2026-12-22：decide(status="superseded") 曾能写出单向状态而 doctor 报 ok。
    seen_sup = set()
    for n in nodes.values():
        if n["type"] != "position":
            continue
        if n.get("status") == "superseded":
            links = n.get("superseded_by") or []
            if not links:
                problems.append({"kind": "单向取代", "target": n["id"],
                                 "detail": "状态是 superseded，但没有 superseded_by"})
            for new_id in links:
                key = (n["id"], str(new_id))
                if key in seen_sup:
                    continue
                seen_sup.add(key)
                new = nodes.get(str(new_id))
                if not new or new.get("type") != "position":
                    problems.append({"kind": "取代链接断裂", "target": n["id"],
                                     "detail": "superseded_by 指向不存在：%s" % new_id})
                elif n["id"] not in (new.get("supersedes") or []):
                    problems.append({"kind": "取代链接不双向", "target": n["id"],
                                     "detail": "新节点 %s 没有 supersedes 回指" % new_id})
        for old_id in n.get("supersedes") or []:
            key = (str(old_id), n["id"])
            if key in seen_sup:
                continue
            seen_sup.add(key)
            old = nodes.get(str(old_id))
            if not old or old.get("type") != "position":
                problems.append({"kind": "取代链接断裂", "target": n["id"],
                                 "detail": "supersedes 指向不存在：%s" % old_id})
            elif (old.get("status") != "superseded"
                  or n["id"] not in (old.get("superseded_by") or [])):
                problems.append({"kind": "取代链接不双向", "target": n["id"],
                                 "detail": "旧节点 %s 没有 superseded_by 回指" % old_id})

    # 状态/锚点/撤回事件必须带作者签字（迁移写 by=migrate，保留旧账来源）。
    p = path_of(root)
    if p.exists():
        for line_no, line in enumerate(
                p.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            s = line.strip()
            if not s:
                continue
            try:
                obj = json.loads(s)
            except ValueError:
                continue
            if not isinstance(obj, dict):
                continue
            if obj.get("type") in ("status", "patch", "retract"):
                by = obj.get("by")
                if by not in ("author", "migrate"):
                    problems.append({
                        "kind": "变更缺作者签字", "target": "第 %d 行" % line_no,
                        "detail": "%s 由 by=%r 写入；状态/锚点/撤回只能作者签"
                                  % (obj.get("type"), by)})

    for line, why in broken:
        problems.append({"kind": "坏行", "target": "第 %d 行" % line, "detail": why})

    return {"ok": not problems, "nodes": len(nodes), "problems": problems}


def timeline(root=".", limit=120, order="asc"):
    """否定史：所有动作按时间排开，从早到晚。只读。

    比"按问题分组"更适合回答"这本书是怎么被骂到现在的"。
    """
    p = path_of(root)
    if not p.exists():
        return []
    objs = []
    for line in p.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if s:
            try:
                objs.append(json.loads(s))
            except ValueError:
                continue
    nodes, _ = load(root)
    undone = {o.get("undo_of") for o in objs if o.get("undo_of")}
    rows = []
    for seq, o in enumerate(objs):
        typ = o.get("type")
        if typ in ("retract",) or o.get("undo_of"):
            continue
        if o.get("id") in undone:
            continue  # 这条已被撤销，不该出现在否定史里
        if typ == "status":
            tgt = nodes.get(str(o.get("target")))
            if not tgt:
                continue
            if o.get("superseded_by") or o.get("supersedes"):
                label = "取代"
            else:
                label = "改成 %s" % STATUS_LABELS.get(str(o.get("status")), o.get("status"))
            if tgt.get("type") == "position":
                issue = str(tgt.get("issue") or "")
                ver = _version_count(tgt, nodes)
            else:
                issue = tgt["id"]
                ver = 0
            rows.append({"at": o.get("at") or "", "label": label,
                         "text": _clip(tgt.get("text"), 46), "issue": issue,
                         "version": ver, "type": "status", "_seq": seq})
            continue
        if typ not in NODE_TYPES:
            continue
        if str(o.get("id")) not in nodes:
            continue  # 已被撤回的节点，不该出现在否定史里
        if typ == "issue":
            label, issue, ver = "记问题", o["id"], 0
        elif typ == "position":
            label, issue = "提写法", str(o.get("issue") or "")
            ver = _version_count(nodes[o["id"]], nodes)
        else:
            label = "写论证"
            par = nodes.get(str(o.get("position")))
            issue = str((par or {}).get("issue") or "")
            ver = 0
        rows.append({"at": o.get("at") or "", "label": label,
                     "text": _clip(o.get("text"), 46), "issue": issue,
                     "version": ver, "type": typ, "_seq": seq})
    rows.sort(key=lambda x: (x["at"] or "", x.get("_seq", 0)))
    if order == "desc":
        rows.reverse()
        return rows[:limit]
    return rows[-limit:]


def reattach(root=".", position="", issue="", *, by="author"):
    """把一条挂错（或挂空）的写法重新挂到某个问题下。只追加 patch 事件。"""
    if str(by or "") != "author":
        raise ValueError("重新挂接要作者签")
    nodes, _ = load(root)
    if position not in nodes or nodes[position]["type"] != "position":
        raise ValueError("找不到这条写法：%s" % position)
    if issue not in nodes or nodes[issue]["type"] != "issue":
        raise ValueError("找不到这个问题：%s" % issue)
    return _append(root, {"id": _eid(), "type": "patch", "target": position,
                          "issue": issue, "by": by, "at": _now()})


def resolve_double(root=".", issue="", keep="", *, by="author"):
    """同一问题下有多条现行时，指定保留哪条，其余逐个被它取代。"""
    if str(by or "") != "author":
        raise ValueError("定夺要作者签")
    nodes, _ = load(root)
    iss = nodes.get(issue)
    if not iss or iss.get("type") != "issue":
        raise ValueError("找不到这个问题：%s" % issue)
    keeper = nodes.get(keep)
    if (not keeper or keeper.get("type") != "position"
            or keeper.get("issue") != issue or keeper.get("status") != "accepted"):
        raise ValueError("保留的那条必须是这个问题下已定的写法")
    others = [n for n in nodes.values()
              if n["type"] == "position" and n.get("issue") == issue
              and n.get("status") == "accepted" and n["id"] != keep
              and not n.get("superseded_by")]
    for o in others:
        supersede(root, o["id"], keep, by=by)
    return {"superseded": [o["id"] for o in others]}


def repair_options(root="."):
    """自检结果的"出路"：每条问题给出可选的下一步，不替人做决定。"""
    d = doctor(root)
    nodes, _ = load(root)
    out = []
    for prob in d["problems"]:
        item = dict(prob)
        item["options"] = []
        if prob["kind"] == "孤儿写法":
            pos = nodes.get(prob["target"]) or {}
            a = pos.get("anchor") or {}
            cands = [n for n in nodes.values() if n["type"] == "issue"
                     and (not a.get("book") or (n.get("anchor") or {}).get("book") == a.get("book"))
                     and (a.get("chapter") is None
                          or (n.get("anchor") or {}).get("chapter") == a.get("chapter"))]
            item["options"] = [{"action": "reattach", "issue": n["id"],
                                "label": "挂到：%s" % _clip(n["text"], 36)} for n in cands[:3]]
        elif prob["kind"] == "多条现行":
            for pid in (prob.get("ids") or [])[:3]:
                item["options"].append({
                    "action": "resolve_double", "issue": prob["target"], "keep": pid,
                    "label": "以 %s 为准" % _clip(str(pid), 20)})
        out.append(item)
    return {"ok": d["ok"], "nodes": d["nodes"], "problems": out}


def export_markdown(root=".", verified=None):
    """导出一份人读的账：按问题分组，写清状态、说法、论证、锚点。

    导出的东西给人看、给别的工具贴。没有花哨排版，也不写"不是 X 而是 Y"这种句子。
    """
    rows = tree(root)
    ev = evidence(root)
    out = ["# 批评账", "",
           "- 导出时间：%s" % _now(),
           "- 问题 %d 个 / 已定 %d 条 / 未结 %d 个"
           % (ev["rounds"], ev["settled_positions"], ev["open_issues"]),
           ""]
    for iss in rows:
        state = "已结案" if iss.get("status") == "settled" else "未结"
        out.append("## [%s / %s] %s" % (DEPTH_LABELS.get(iss.get("depth"), "?"),
                                        state, iss["text"]))
        out.append("")
        poss = iss.get("positions") or []
        if not poss:
            out.append("（还没有候选写法）")
            out.append("")
            continue
        for p in poss:
            a = p.get("anchor") or {}
            where = []
            if a.get("chapter"):
                where.append("第 %s 章" % a["chapter"])
            if a.get("term"):
                where.append("词：%s" % a["term"])
            if a.get("quote"):
                where.append("原文：%s" % _clip(a["quote"], 40))
            mark = ""
            if verified and p["id"] in verified:
                mark = "（锚点：%s）" % ("仍在" if verified[p["id"]] == "ok" else "已漂")
            out.append("- **%s**：%s%s%s" % (
                STATUS_LABELS.get(p.get("status"), p.get("status")),
                p["text"],
                ("（%s）" % " · ".join(where)) if where else "", mark))
            for arg in p.get("arguments") or []:
                out.append("    - %s：%s" % ("支持" if arg["stance"] == "pro" else "反对",
                                            arg["text"]))
        out.append("")
    live = settled(root)
    if live:
        out.append("## 已定、未被取代")
        out.append("")
        for p in live:
            out.append("- %s" % p["text"])
        out.append("")
    return "\n".join(out)


def _docx_text(path):
    """从 docx 里抽正文（docx 就是 zip + xml，零依赖）。段落之间换行。"""
    try:
        with zipfile.ZipFile(str(path)) as z:
            xml = z.read("word/document.xml").decode("utf-8", "replace")
    except (OSError, KeyError, zipfile.BadZipFile):
        return ""
    xml = xml.replace("</w:p>", "\n").replace("</w:tr>", "\n")
    return re.sub(r"<[^>]+>", "", xml)


def _iter_texts(base):
    """目录下的正文：md/txt 直接读，docx 抽正文。其余格式不收，不猜。"""
    for p in sorted(Path(base).rglob("*")):
        suf = p.suffix.lower()
        if suf in (".md", ".txt"):
            yield _norm(p.read_text(encoding="utf-8-sig", errors="replace"))
        elif suf == ".docx":
            txt = _docx_text(p)
            if txt.strip():
                yield _norm(txt)


def undo_history(root=".", n=10):
    """最近可撤销的操作，从新到旧。只读，用来告诉人"撤销会撤掉什么"。"""
    p = path_of(root)
    if not p.exists():
        return []
    objs = []
    for line in p.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if s:
            try:
                objs.append(json.loads(s))
            except ValueError:
                continue
    done = {o.get("undo_of") for o in objs if o.get("undo_of")}
    seen, out = set(), []
    for o in reversed(objs):
        if o.get("type") == "retract" or o.get("undo_of"):
            continue
        if o.get("id") in done:
            continue
        gid = o.get("gid") or o.get("id")
        if gid in seen:
            continue
        seen.add(gid)
        tgt = str(o.get("target") or o.get("id"))
        if o.get("type") in NODE_TYPES:
            label = "新增%s：%s" % (
                {"issue": "问题", "position": "写法", "argument": "论证"}[o["type"]],
                _clip(o.get("text"), 24))
        elif o.get("superseded_by") or o.get("supersedes"):
            label = "取代：%s" % tgt
        else:
            label = "改状态：%s -> %s" % (tgt, o.get("status"))
        out.append({"id": o.get("id"), "gid": gid, "label": label,
                    "at": o.get("at") or "", "type": o.get("type")})
        if len(out) >= n:
            break
    return out


def verify_anchors(root=".", texts_dir=None, books_dir=None):
    """只读复查：position 的 anchor.quote 是否还出现在正文里。

    命中 = 还能定位；missing = 正文改过，锚点已漂 —— 此时不能拿它硬指位置。
    """
    nodes, _ = load(root)
    books = Path(books_dir) if books_dir else None
    book_of = {}
    for n in nodes.values():
        if n["type"] == "position":
            book_of[n["id"]] = str((n.get("anchor") or {}).get("book") or "")

    pending = []
    for n in nodes.values():
        if n["type"] != "position":
            continue
        a = n.get("anchor") or {}
        q = _norm(a.get("quote"))
        if q:
            pending.append((n, a, q))
    if not pending:
        return {"checked": 0, "ok": 0, "missing": [], "rows": [],
                "corpus_files": 0, "note": "账里没有任何带原文锚点的写法"}

    if texts_dir:
        bases = [Path(texts_dir)]
    else:
        # 不自动扫 data/books：那里可能全是一次性测试产物（2026-12-12 作者指出）。
        # 真书目录必须显式给（--texts / --books），否则只认当前书的 data/chapters。
        bases = [Path(root) / "data" / "chapters"]
    corpus = []
    for base in bases:
        if not base.is_dir():
            continue
        corpus.extend(_iter_texts(base))
    rows = []
    for n, a, q in pending:
        scope_corpus = corpus
        bk = book_of.get(n["id"]) or ""
        if bk and books and books.is_dir() and not texts_dir:
            own = books / bk / "chapters"
            if own.is_dir():
                scope_corpus = list(_iter_texts(own))
        rows.append({"position": n["id"], "issue": str(n.get("issue") or ""),
                     "text": _clip(n["text"], 60),
                     "quote": _clip(a.get("quote"), 40), "book": bk,
                     "state": "ok" if any(q in c for c in scope_corpus) else "missing"})
    return {"checked": len(rows),
            "ok": sum(1 for r in rows if r["state"] == "ok"),
            "missing": [r for r in rows if r["state"] == "missing"],
            "rows": rows, "corpus_files": len(corpus)}


def evidence(root=".", tail=5):
    """收敛**证据**，不是结论。关不关、算不算灵魂，由作者签。"""
    nodes, _ = load(root)
    issues = sorted([n for n in nodes.values() if n["type"] == "issue"],
                    key=lambda x: (x.get("at") or ""))
    recent = issues[-tail:]
    depths = [n.get("depth") for n in recent]
    return {
        "rounds": len(issues),
        "recent_depths": depths,
        "recent_root": depths.count("root"),
        "open_issues": len(open_issues(root)),
        "settled_positions": len(settled(root)),
        "note": "这是证据，不是结论：收敛要作者签字（settle_issue / decide accepted）。",
    }


def prompt_entries(root=".", book=None):
    """注入块的结构化原料（四账合并器直接消费，不重复解析文案）。"""
    nodes, _ = load(root)
    if book:
        nodes = {k: v for k, v in nodes.items() if _book_ok(v, book)}
    out = []

    def _why(pid):
        args = [n for n in nodes.values()
                if n["type"] == "argument" and n.get("position") == pid
                and n.get("stance") == "con"]
        return args[-1]["text"] if args else ""

    rejected = [n for n in nodes.values()
                if n["type"] == "position"
                and n.get("status") in ("rejected", "superseded")]
    rejected.sort(key=lambda x: (x.get("at") or "", x.get("_seq", 0)), reverse=True)
    for p in rejected:
        out.append({"seq": p.get("_seq", 0), "id": p["id"],
                    "kind": "superseded" if p.get("status") == "superseded"
                    else "rejected",
                    "text": p.get("text") or "", "reason": _why(p["id"]),
                    "anchor": p.get("anchor") or {}})

    live = [n for n in nodes.values()
            if n["type"] == "position" and n.get("status") == "accepted"
            and not n.get("superseded_by")]
    live.sort(key=lambda x: (x.get("at") or "", x.get("_seq", 0)))
    for p in live:
        out.append({"seq": p.get("_seq", 0), "id": p["id"], "kind": "accepted",
                    "text": p.get("text") or "", "reason": "",
                    "anchor": p.get("anchor") or {}})

    def _last_touch(iss):
        last = iss.get("at") or ""
        for x in nodes.values():
            if x.get("issue") == iss["id"]:
                last = max(last, x.get("at") or "")
        return last

    opens = [n for n in nodes.values()
             if n["type"] == "issue" and n.get("status") != "settled"]
    opens.sort(key=lambda x: (_last_touch(x), x.get("_seq", 0)), reverse=True)
    for iss in opens:
        out.append({"seq": iss.get("_seq", 0), "id": iss["id"], "kind": "open",
                    "text": iss.get("text") or "", "reason": "",
                    "depth": iss.get("depth"), "anchor": iss.get("anchor") or {}})
    return out


def for_prompt(root=".", max_chars=1500, only_open=False, book=None):
    """注入块：已否不许重提；已定要守住；未结的问题待讨论。

    三段共用同一个**硬**字数预算；超了就在末尾说明还有多少没放进来。
    2026-12-22：加 book 过滤；尾部说明也算预算（此前 400 预算实测回 444 字）。
    """
    try:
        max_chars = int(max_chars)
    except (TypeError, ValueError):
        max_chars = 1500
    if max_chars <= 0:
        return ""
    header = ("以下是这本书的批评账。已否的不要再提，已定的必须守住，未结的才讨论。"
              if not only_open else
              "以下是这本书还没解决的问题。动笔前挑相关的说，已定的不要推翻。")
    if max_chars <= len(header) + 1:
        return header[:max_chars]
    entries = prompt_entries(root, book=book)
    if not entries:
        return ""
    lines = [header]
    used = len(header) + 1
    # 给"另有 N 条"说明留固定余量；小预算（<200）不预留，最后硬截断。
    reserve = 100 if max_chars >= 200 else 0
    limit = max_chars - reserve
    dropped = 0

    def push(seg):
        nonlocal used
        if used + len(seg) + 1 > limit:
            return False
        lines.append(seg)
        used += len(seg) + 1
        return True

    rejected = [] if only_open else [e for e in entries
                                     if e["kind"] in ("rejected", "superseded")]
    for e in rejected:
        tag = "已否" if e["kind"] == "rejected" else "已被取代"
        seg = "- [%s] %s%s" % (
            tag, _clip(e["text"], 70),
            (" —— 理由：" + _clip(e["reason"], 70)) if e.get("reason") else "")
        if not push(seg):
            dropped += 1

    live = [] if only_open else [e for e in entries if e["kind"] == "accepted"]
    if live:
        if push("") and push("已定、必须守住："):
            for e in live:
                if not push("- %s" % _clip(e["text"], 90)):
                    dropped += 1
        else:
            dropped += len(live)

    opens = [e for e in entries if e["kind"] == "open"]
    if opens:
        if push("") and push("未结、待讨论的问题："):
            for e in opens:
                if not push("- [%s] %s" % (
                        DEPTH_LABELS.get(e.get("depth"), "?"),
                        _clip(e["text"], 80))):
                    dropped += 1
        else:
            dropped += len(opens)

    if dropped:
        note = ("- ……另有 %d 条没放进来（预算 %d 字），见 data/critique/nodes.jsonl"
                % (dropped, max_chars))
        lines.append(note)
    text = "\n".join(lines)
    if len(text) > max_chars:
        text = text[:max_chars]
    return text


def _norm(text):
    """比较用归一：只留汉字/字母/数字。"""
    return "".join(re.findall(r"[A-Za-z0-9\u4e00-\u9fff]+", str(text or "")))


def _clip(text, n):
    s = " ".join(str(text or "").split())
    return s if len(s) <= n else s[:n] + "…"


def stats(root="."):
    nodes, broken = load(root)
    by_type = {}
    for n in nodes.values():
        by_type[n["type"]] = by_type.get(n["type"], 0) + 1
    return {"total": len(nodes), "by_type": by_type, "broken_lines": len(broken)}


# ---------------------------------------------------------------- 迁移（一次性）
def migrate_legacy(root=".", src=None, dry_run=True):
    """把旧的 spiral.jsonl 转成 IBIS 结构。

    分组规则：同一 `target_key`（没写就退回归一化后的 target）落到**同一个 issue**，
    组内每条旧记录成为一个 position(rejected) + argument(con)；`survives` 落成
    accepted 的 position。组内后面某条的 `overturns` 若**精确命中**更早的 survives，
    就把那条标 superseded —— 接不上的一律进 `unmatched_overturns`，不猜。

    目标已有节点时拒绝执行，避免重复导入。
    """
    nodes, _ = load(root)
    if nodes:
        raise ValueError("目标账里已有节点，拒绝重复迁移（先清空 data/critique/nodes.jsonl）")
    src = Path(src) if src else (Path(root) / "data" / "critique" / "spiral.jsonl")
    if not src.exists():
        raise ValueError("找不到旧账：%s" % src)
    rows = []
    for line in src.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if not s:
            continue
        try:
            obj = json.loads(s)
        except ValueError:
            continue
        if isinstance(obj, dict) and obj.get("target"):
            rows.append(obj)
    if dry_run:
        return {"would_import": len(rows), "src": str(src)}

    rank = {"surface": 1, "structure": 2, "root": 3}
    groups = {}
    for r in rows:
        key = str(r.get("target_key") or "").strip() or _norm(r.get("target"))
        groups.setdefault(key, []).append(r)

    unmatched = []
    for key, grp in groups.items():
        grp.sort(key=lambda x: x.get("at") or "")
        first = grp[0]
        deepest = max((x.get("level") or "surface" for x in grp),
                      key=lambda lv: rank.get(lv, 0))
        a0 = {"chapter": first.get("chapter"), "term": first.get("term") or "",
              "quote": "", "para_hash": ""}
        iss = {
            "id": _nid("issue", key), "type": "issue",
            "text": "（迁移）%s" % (str(first.get("target_key") or "").strip()
                                   or first.get("target")),
            "depth": deepest, "parent": "", "scope": first.get("scope") or "book",
            "status": "open", "by": "migrate", "anchor": a0,
            "at": first.get("at") or _now(),
        }
        _append(root, iss)

        pool = []
        for r in grp:
            a = {"chapter": r.get("chapter") or a0["chapter"],
                 "term": r.get("term") or a0["term"], "quote": "", "para_hash": ""}
            tmp = _nid("tmp", str(r.get("target")))
            surv_text = str(r.get("survives") or "")
            sid = _nid("position", surv_text) if surv_text else None
            hit = None
            on = _norm(r.get("overturns"))
            if on:
                for s_text, s_id in pool:
                    sn = _norm(s_text)
                    if sn and (sn in on or on == sn):
                        hit = s_id
                        break
                if not hit:
                    text = str(r.get("overturns"))
                    unmatched.append(text)
                    # 不吞掉：落成一个开着的 issue，作者点一次就能承接
                    _append(root, {
                        "id": _nid("issue", "pending:" + text), "type": "issue",
                        "text": "（旧账待承接）%s" % text,
                        "depth": r.get("level") or "surface", "parent": "",
                        "scope": r.get("scope") or "book", "status": "open",
                        "by": "migrate", "anchor": dict(a), "at": r.get("at") or _now(),
                    })
            # 承接时双向写：旧 survives ↔ 新 survives（没有新 survives 就用新 target 承接）
            new_for_old = sid or tmp
            if hit:
                _append(root, {"id": _eid(), "type": "status", "target": hit,
                               "status": "superseded", "superseded_by": [new_for_old],
                               "by": "migrate",
                               "note": "迁移承接旧账 overturns",
                               "at": r.get("at") or _now()})
            pos = {
                "id": tmp, "type": "position", "text": str(r.get("target")),
                "issue": iss["id"], "status": "rejected", "scope": iss["scope"],
                "by": "migrate",
                "supersedes": [hit] if (hit and not sid) else [], "anchor": a,
                "at": r.get("at") or _now(),
            }
            _append(root, pos)
            if r.get("critique"):
                _append(root, {
                    "id": _nid("argument", str(r.get("critique"))), "type": "argument",
                    "text": str(r.get("critique")), "position": pos["id"],
                    "stance": "con", "by": "migrate", "at": r.get("at") or _now(),
                })
            if surv_text:
                _append(root, {
                    "id": sid, "type": "position", "text": surv_text,
                    "issue": iss["id"], "status": "accepted", "scope": iss["scope"],
                    "by": "migrate", "supersedes": [hit] if hit else [], "anchor": a,
                    "at": r.get("at") or _now(),
                })
                pool.append((surv_text, sid))
    return {"imported": len(rows), "issues": len(groups), "src": str(src),
            "unmatched_overturns": unmatched}


# ---------------------------------------------------------------- CLI
def main(argv=None):
    ap = argparse.ArgumentParser(description="批评地图 IBIS+ADR（独立原型）")
    ap.add_argument("--root", default=".")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("say", help="作者一句话录入（建 issue）")
    p.add_argument("text")
    p.add_argument("--depth", default="surface", choices=list(DEPTHS))
    p.add_argument("--scope", default="book")
    p.add_argument("--chapter", type=int)
    p.add_argument("--term", default="")
    p.add_argument("--quote", default="")
    p.add_argument("--parent", default="")

    p = sub.add_parser("propose", help="给 issue 提候选写法")
    p.add_argument("issue")
    p.add_argument("text")
    p.add_argument("--quote", default="", help="原文锚点（可空）")

    p = sub.add_parser("argue", help="给 position 写论证")
    p.add_argument("position")
    p.add_argument("text")
    p.add_argument("--stance", default="con", choices=list(STANCES))

    p = sub.add_parser("decide", help="给 position 定状态（accepted/rejected 只能作者）")
    p.add_argument("position")
    p.add_argument("status", choices=list(POSITION_STATUS))

    p = sub.add_parser("revise", help="改一条写法（版本链）")
    p.add_argument("position")
    p.add_argument("text")
    p.add_argument("--quote", default="")

    p = sub.add_parser("versions", help="看一条写法的版本链")
    p.add_argument("position")

    p = sub.add_parser("supersede", help="新取代旧（双向）")
    p.add_argument("old")
    p.add_argument("new")

    p = sub.add_parser("reopen", help="重开一个已结案的 issue")
    p.add_argument("issue")
    p.add_argument("--reason", default="")

    p = sub.add_parser("settle", help="结案一个 issue")
    p.add_argument("issue")

    p = sub.add_parser("undo", help="撤销上一次操作（只追加反向事件）")
    p = sub.add_parser("history", help="最近可撤销的操作")
    p.add_argument("--n", type=int, default=10)

    p = sub.add_parser("amend", help="部分被修订")
    p.add_argument("old")
    p.add_argument("new")

    sub.add_parser("tree", help="issue map 的树形结构")
    sub.add_parser("settled", help="已定且未被取代")
    sub.add_parser("open", help="未结的问题")
    sub.add_parser("banned", help="词级禁用")
    p = sub.add_parser("verify", help="锚点是否还在正文里（只读）")
    p.add_argument("--texts", default=None, help="正文目录；默认 data/chapters")
    sub.add_parser("evidence", help="收敛证据（不是结论）")
    p = sub.add_parser("prompt", help="注入块")
    p.add_argument("--budget", type=int, default=1500, help="注入块字数上限")
    p.add_argument("--only-open", action="store_true", help="只带未结问题")
    p = sub.add_parser("requote", help="换一条写法的原文锚点")
    p.add_argument("position")
    p.add_argument("quote")
    p = sub.add_parser("export", help="导出人读的 markdown")
    p.add_argument("--out", default=None)
    p.add_argument("--verify", action="store_true", help="带上锚点状态")
    p.add_argument("--texts", default=None, help="正文目录，配合 --verify")
    sub.add_parser("stats", help="统计")
    sub.add_parser("doctor", help="结构自检（孤儿 / 多条现行 / 坏行）")
    p = sub.add_parser("reattach", help="把写法重新挂到某个问题")
    p.add_argument("position")
    p.add_argument("issue")
    sub.add_parser("repair", help="自检问题 + 可选出路")
    p = sub.add_parser("resolve", help="多条现行时指定保留哪条")
    p.add_argument("issue")
    p.add_argument("keep")
    p = sub.add_parser("archive", help="收起一个已结案的问题")
    p.add_argument("issue")
    p = sub.add_parser("archive-due", help="一次收起所有到期的")
    p.add_argument("--days", type=int, default=90)
    p = sub.add_parser("archive-plan", help="哪些可以收起")
    p.add_argument("--days", type=int, default=90)
    sub.add_parser("chapters", help="按书 / 章统计")
    sub.add_parser("sig", help="账文件指纹")
    p = sub.add_parser("timeline", help="否定史（按时间）")
    p.add_argument("--n", type=int, default=60)

    p = sub.add_parser("migrate", help="从旧 spiral.jsonl 迁移")
    p.add_argument("--src", default=None)
    p.add_argument("--write", action="store_true")

    a = ap.parse_args(argv)
    root = a.root
    try:
        if a.cmd == "say":
            e = say(root, a.text, depth=a.depth, scope=a.scope, chapter=a.chapter,
                    term=a.term, quote=a.quote, parent=a.parent)
            print("已建 issue %s" % e["id"])
        elif a.cmd == "propose":
            e = propose(root, a.issue, a.text, quote=a.quote)
            print("已建 position %s" % e["id"])
        elif a.cmd == "argue":
            e = argue(root, a.position, a.text, stance=a.stance)
            print("已建 argument %s" % e["id"])
        elif a.cmd == "decide":
            decide(root, a.position, a.status, by="author")
            print("已定 %s -> %s" % (a.position, a.status))
        elif a.cmd == "revise":
            e = revise(root, a.position, a.text, quote=a.quote)
            print("已改成新版本 %s" % e["id"])
        elif a.cmd == "versions":
            rows = versions(root, a.position)
            for i, r in enumerate(rows, 1):
                print("%d. [%s] %s" % (i, STATUS_LABELS.get(r["status"], r["status"]),
                                       _clip(r["text"], 70)))
            if not rows:
                print("找不到这条写法")
        elif a.cmd == "supersede":
            supersede(root, a.old, a.new)
            print("已双向标注取代：%s -> %s" % (a.old, a.new))
        elif a.cmd == "settle":
            settle_issue(root, a.issue)
            print("已结案 %s" % a.issue)
        elif a.cmd == "reopen":
            reopen(root, a.issue, reason=a.reason)
            print("已重开 %s" % a.issue)
        elif a.cmd == "history":
            rows = undo_history(root, a.n)
            for r in rows:
                print("- %s  (%s)" % (r["label"], r["at"]))
            if not rows:
                print("没有可撤销的操作")
        elif a.cmd == "undo":
            r = undo(root)
            print("已撤销：" + "；".join(r["undone"]))
        elif a.cmd == "amend":
            amend(root, a.old, a.new)
            print("已标注部分修订：%s <- %s" % (a.old, a.new))
        elif a.cmd == "verify":
            r = verify_anchors(root, a.texts)
            print(json.dumps(r, ensure_ascii=False, indent=2))
        elif a.cmd == "migrate":
            r = migrate_legacy(root, a.src, dry_run=not a.write)
            print(json.dumps(r, ensure_ascii=False))
        elif a.cmd == "export":
            verified = None
            if a.verify:
                vr = verify_anchors(root, a.texts)
                verified = {x["position"]: x["state"] for x in vr["rows"]}
            text = export_markdown(root, verified)
            if a.out:
                Path(a.out).write_text(text, encoding="utf-8")
                print("已写 %s" % a.out)
            else:
                print(text)
        elif a.cmd in ("tree", "settled", "open", "banned", "evidence", "prompt", "stats"):
            _print_view(root, a.cmd)
        return 0
    except ValueError as exc:
        print("拒绝：%s" % exc)
        return 2


def _print_view(root, cmd):
    if cmd == "tree":
        for iss in tree(root):
            print("[%s/%s] %s" % (DEPTH_LABELS.get(iss.get("depth"), "?"),
                                 "已结" if iss.get("status") == "settled" else "未结",
                                 _clip(iss["text"], 70)))
            for p in iss["positions"]:
                print("  (%s) %s" % (STATUS_LABELS.get(p["status"], p["status"]),
                                     _clip(p["text"], 70)))
                for arg in p["arguments"]:
                    print("    %s %s" % ("+" if arg["stance"] == "pro" else "-",
                                         _clip(arg["text"], 70)))
        return
    if cmd == "settled":
        rows = settled(root)
        print("已定且未被取代：%d 条" % len(rows))
        for p in rows:
            print("- %s  ← %s" % (_clip(p["text"], 90), p["id"]))
        return
    if cmd == "open":
        for iss in open_issues(root):
            print("- [%s] %s  (%s)" % (DEPTH_LABELS.get(iss.get("depth"), "?"),
                                       _clip(iss["text"], 80), iss["id"]))
        return
    if cmd == "banned":
        rows = banned_terms(root)
        if not rows:
            print("没有词级禁用")
        for r in rows:
            print("- %s（第 %s 章）—— %s"
                  % (r["term"], r.get("chapter") or "?", _clip(r["why"][0], 80)))
        return
    if cmd == "evidence":
        print(json.dumps(evidence(root), ensure_ascii=False, indent=2))
        return
    if cmd == "prompt":
        print(for_prompt(root) or "（账是空的）")
        return
    if cmd == "stats":
        print(json.dumps(stats(root), ensure_ascii=False))


if __name__ == "__main__":
    sys.exit(main())
