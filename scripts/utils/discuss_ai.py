# -*- coding: utf-8 -*-
"""讨论 AI 轮：让 AI 真的说一轮（C1/C2/C18，2026-11-16）。

## 为什么要有这个模块

`DiscussThreadPanel.vue` 上那个"以 AI 身份说"按钮，点下去是**作者自己替 AI 打字**：
`POST /discuss/say {role:"ai"}` 只是把一个字符串追加进 md。于是"讨论"退化成
作者对着一个文本框自己跟自己讲两遍。这个模块补的就是中间那一步。

## 三条设计约定（别自己改）

1. **一次触发 = 一次单发调用。** 不做常驻会话、不做自动连发 —— 与"用户踢一脚，
   AI 走一下"的全局约定一致（作者 2026-11-16 拍板）。多轮靠会话体续，
   不靠进程活着。
2. **流式 + 可中断。** 走 `client._post_chat_stream(..., stop_flag=)`：作者随时
   能按"让 AI 闭嘴"。停止延迟上限 ≈ 一个流块的到达间隔，已生成的 token 已经计费
   （界面上不许写"已取消，未扣费"）。
3. **半截不落盘。** 被停 / `finish_reason == "length"` / JSON 解析失败 → 都**不算一轮**，
   残片进 `data/state/truncated/`。讨论稿是会被当记忆喂后续所有轮次的，
   半句话留在里面等于让模型记住自己没说完的话（同 `AGENTS.md` 的产出契约）。

## 引文校验

`evidence` 里的 quote 必须**逐字**命中本章正文（去空白后比较；整句没命中就退一步
用前 12 字比对，容尾部截断）。一条都命中不了 → 整轮拒绝（`missing_quote`），
不许"看着像"的判断混进讨论稿。非 quote 类（setting/judge/outline）不比对原文，
但必须写清是哪一条。
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

from utils import discussion
from utils import discuss_actions

SYSTEM_TEMPLATE = "discuss_ai.md"
MAX_OUTPUT_TOKENS = 1600          # 一轮发言的上限：再长就不是发言是正文了
BODY_CAP = 9000                   # 本章正文进背景的字数上限
QUOTE_FALLBACK_HEAD = 12          # 整句没命中时，用前 N 字再比一次
TRUNCATED_DIR = Path("data") / "state" / "truncated"
SELF_TASK_DIR = Path("data") / "state" / "tasks" / "self" / "discuss"

STANCES = ("push", "question", "concede", "summarize")
ACTION_KINDS = ("none", "suggest_edit", "rewrite_chapter", "refine_paragraph")
EVIDENCE_KINDS = ("quote", "setting", "judge", "outline")
#: DKE 吸收（2026-12-21）：一轮最多给 2–4 个改法，每个必须带齐四行差异。
OPTION_DIFF_KEYS = ("剧情", "角色", "伏笔账", "代价")
OPTION_MIN, OPTION_MAX = 2, 4

#: 失败类型。**前端要按它说人话**，别拿异常堆栈给作者看。
ERROR_KINDS = ("no_chapter", "model_error", "stopped", "truncated",
               "bad_json", "bad_payload", "missing_quote", "no_evidence")


class DiscussAIError(Exception):
    """带 kind 的失败：kind 进 job 结果，前端按它给处置建议。"""

    def __init__(self, kind, msg, **extra):
        super().__init__(msg)
        self.kind = str(kind or "model_error")
        self.extra = extra


# ---------------------------------------------------------------- 提示词装配
def _strip_frontmatter(text: str) -> str:
    try:
        from utils.template_loader import FRONTMATTER_RE
        m = FRONTMATTER_RE.match(text or "")
        if m:
            return (text or "")[m.end():]
    except Exception:                                          # noqa: BLE001
        pass
    m = re.match(r"^---\s*\n.*?\n---\s*\n", text or "", re.S)
    return (text or "")[m.end():] if m else (text or "")


def system_prompt(root=".") -> str:
    """讨论轮的固定 system 段（逐字不变 —— 改了等于让前缀缓存失效）。"""
    for p in (Path(root) / "prompts" / SYSTEM_TEMPLATE, Path("prompts") / SYSTEM_TEMPLATE):
        if p.exists():
            try:
                return _strip_frontmatter(p.read_text(encoding="utf-8")).strip()
            except OSError:
                continue
    raise DiscussAIError("model_error", "提示词模板缺失：prompts/" + SYSTEM_TEMPLATE)


def chapter_body(chapter, root=".") -> tuple:
    """取这一章最接近成品的一层正文。返回 (text, layer)；没有正文返回 ("", "")。"""
    if discussion.is_book_scope(chapter):
        return "", ""                      # 书级讨论没有本章正文（详情见 discuss_context）
    root = Path(root)
    for layer in ("refined", "checked", "raw"):
        p = root / "data" / "chapters" / layer / ("%02d.md" % int(chapter))
        if p.exists():
            try:
                return p.read_text(encoding="utf-8"), layer
            except OSError:
                continue
    return "", ""


def chapter_outline(chapter, root=".") -> str:
    if discussion.is_book_scope(chapter):
        return ""
    p = Path(root) / "data" / "outline" / "chapters" / ("%02d.md" % int(chapter))
    try:
        return p.read_text(encoding="utf-8") if p.exists() else ""
    except OSError:
        return ""


def _authority_of(kind):
    """证据 kind → 裁判源 `{source, rank, label}`（未知源返回 None，不猜）。"""
    try:
        from utils.evidence_authority import rank_source
        rank, label = rank_source(kind)
        if rank is None:
            return None
        return {"source": str(kind), "rank": int(rank), "label": label}
    except Exception:                                          # noqa: BLE001
        return None


def draft_chapter_numbers(root="."):
    """成稿期语境要载入的章号（refined/checked/raw 任一层的数字文件）。"""
    nums = set()
    rootp = Path(root)
    for layer in ("refined", "checked", "raw"):
        d = rootp / "data" / "chapters" / layer
        if not d.is_dir():
            continue
        for p in d.glob("*.md"):
            if p.stem.isdigit():
                nums.add(int(p.stem))
    return sorted(nums)


def draft_chapters(root="."):
    """成稿期要核验/载入的各章正文：[{chapter, layer, text}]（越高层优先）。"""
    out = []
    for n in draft_chapter_numbers(root):
        body, layer = chapter_body(n, root)
        if str(body or "").strip():
            out.append({"chapter": n, "layer": layer, "text": body})
    return out


def _norm(s: str) -> str:
    """比较用归一：去空白（模型常把换行/空格改掉，那不算改原文）。"""
    return re.sub(r"\s+", "", str(s or ""))


def session_keep(cfg=None) -> int:
    v = ((cfg or {}).get("discuss") or {}).get("session_keep")
    try:
        return max(0, int(v)) if v is not None else discussion.SESSION_KEEP_DEFAULT
    except (TypeError, ValueError):
        return discussion.SESSION_KEEP_DEFAULT


def compress_after(cfg=None) -> int:
    """超过多少轮开始压缩会话（C11）。配置 `discuss.compress_after`，默认 24。"""
    v = ((cfg or {}).get("discuss") or {}).get("compress_after")
    try:
        return max(1, int(v)) if v is not None else discussion.SESSION_COMPRESS_AFTER_DEFAULT
    except (TypeError, ValueError):
        return discussion.SESSION_COMPRESS_AFTER_DEFAULT


def compress_if_needed(chapter, topic, root=".", cfg=None):
    """跑完一轮之后顺手压一次（**压的是上一批老轮次**，不碰这一轮）。

    为什么放在轮末而不是轮首：轮首压缩会让本轮的 messages 与上一轮完全不同，
    `build_messages` 的前缀就对不上缓存了（D3 那类事故）。轮末压，下一轮读到的是
    已压缩的 session —— 稳定，且压缩事件本身留痕在 session 里。
    """
    try:
        return discussion.compress_session(
            chapter, topic, root=root, keep=session_keep(cfg),
            threshold=compress_after(cfg))
    except Exception as e:                                     # noqa: BLE001
        # 压缩失败不该让"这一轮"失败（讨论稿已落），但必须留痕
        print("[discuss_ai] ⚠ 会话压缩失败（不影响本轮，下一轮会重试）：%s" % e)
        return None


def build_messages(chapter, topic, hint="", root=".", cfg=None):
    """装配一轮请求。返回 (messages, meta)。

    形状：固定 system → 本讨论背景 system → 历史（user/assistant）→ 本轮指令 user。
    背景用**第二条 system** 而不是 user：这样历史里第一条即使是作者发言，
    也不会出现"两条 user 连着"的歧义（哪句才是作者的话）。
    前缀缓存：前两条 system 在开题后逐字不变，历史只往后追加。

    ## 2026-12-02（方案 D）：上下文装配外包给“语境”

    这一函数原先自己拼背景（本章大纲 + 正文 + 章约束）。现在背景段由
    `discuss_context.for_chapter(chapter)` 决定：
      - 章级（正整数）→ `ChapterContext`，**与原实现逐字一致**
      - 书级已成稿 → `BookDraftContext`：跨章正文 + 裁判源 + 驳回账，允许 quote
      - 书级未成稿 → `BookContext`：开写前谈"写什么"，
        读已答内容 + 设定/大纲（常为空）+ 旧结论，且**禁止 quote 证据**
    多轮跑、历史、压缩摘要、本轮指令全不变 —— 那是**怎么跑**，与"给它看什么"分开。
    """
    from utils import discuss_context

    ctx = discuss_context.for_chapter(chapter, root)
    chapter_key = discussion.scope_key(chapter)
    msgs = [{"role": "system", "content": system_prompt(root)}]

    bg_text = ctx.background(topic, root=root, cfg=cfg)
    # 2026-12-02：先建一次，仅为拿到 meta 里的 body 信息（章级才有）。
    # 书级没有正文/大纲，这两个量就是 0。
    body_layer, body_chars = "", 0
    if ctx.scope == "chapter":
        body, body_layer = chapter_body(chapter, root)
        body_chars = len(body)
    elif ctx.scope == "book_draft":
        from utils import discuss_context as _dc
        body_layer = "book"
        body_chars = sum(len(c.get("text") or "") for c in _dc.draft_chapters(root))
    msgs.append({"role": "system", "content": bg_text})

    hist, omitted = discussion.session_messages(chapter_key, topic, root,
                                               keep=session_keep(cfg))
    if omitted:
        msgs.append({"role": "system",
                     "content": "（更早的第 %s 轮没有带上；需要时看讨论稿原文，别猜。）"
                                % "、".join(str(x) for x in omitted[:20])})
    msgs.extend(hist)

    ask = "轮到你说这一轮。"
    if str(hint or "").strip():
        ask += "\n\n作者给你的提示：%s" % str(hint).strip()
    else:
        ask += "\n\n作者没有给提示 —— 你按上面讨论停下的地方接着往下说。"
    ask += "\n\n只输出 JSON 对象（字段见你的系统提示），不要解释文字。"
    msgs.append({"role": "user", "content": ask})
    return msgs, {"chapter": discussion.scope_value(chapter), "topic": topic,
                  "scope": ctx.scope, "body_layer": body_layer,
                  "body_chars": body_chars, "history": len(hist),
                  "omitted_rounds": omitted}


# ---------------------------------------------------------------- 解析与校验
def _as_bool(v):
    """把模型可能写成的 true/false 字符串也认下来；认不出按 False。"""
    if isinstance(v, bool):
        return v
    if isinstance(v, str):
        return v.strip().lower() in ("true", "1", "yes", "是")
    return bool(v)


def _parse_options(raw):
    """解析可选的 2–4 个改法（多方案）。没有就返回 []。

    规则与 `options` 一节的提示词同源：要么不写，要么 2–4 条；每条要有
    `label` 与四齐的 `diff4`（剧情 / 角色 / 伏笔账 / 代价）。不合法整轮拒收 ——
    半个方案卡比没有方案卡更容易误导作者。
    """
    if raw in (None, []):
        return []
    if not isinstance(raw, list):
        raise DiscussAIError("bad_payload", "options 要么不写，要么是 2–4 条的数组")
    if not (OPTION_MIN <= len(raw) <= OPTION_MAX):
        raise DiscussAIError(
            "bad_payload",
            "options 要么不写，要么给 %d–%d 个改法（收到 %d 个）"
            % (OPTION_MIN, OPTION_MAX, len(raw)))
    out = []
    for i, item in enumerate(raw):
        if not isinstance(item, dict):
            raise DiscussAIError("bad_payload", "options[%d] 不是对象" % i)
        label = str(item.get("label") or "").strip()
        if not label:
            raise DiscussAIError("bad_payload", "options[%d] 缺少 label（改法的名字）" % i)
        diff = item.get("diff4")
        if not isinstance(diff, dict):
            raise DiscussAIError("bad_payload",
                                 "options[%d].diff4 必须是对象（四行差异）" % i)
        clean_diff = {}
        for key in OPTION_DIFF_KEYS:
            val = diff.get(key)
            text = str(val or "").strip() if isinstance(val, (str, int, float)) else ""
            if not text:
                raise DiscussAIError(
                    "bad_payload",
                    "options[%d].diff4 缺少非空的“%s”" % (i, key))
            clean_diff[key] = text
        risks = item.get("risk_flags")
        if risks is None:
            risks = []
        elif isinstance(risks, str):
            risks = [risks]
        if not isinstance(risks, list):
            raise DiscussAIError("bad_payload",
                                 "options[%d].risk_flags 必须是字符串数组" % i)
        clean_risks = [str(x).strip() for x in risks if str(x).strip()]
        opt_id = str(item.get("id") or "").strip() or chr(ord("A") + i)
        out.append({
            "id": opt_id,
            "label": label,
            "diff4": clean_diff,
            "risk_flags": clean_risks,
            "insufficient_basis": _as_bool(item.get("insufficient_basis", False)),
        })
    return out


def parse_turn(raw):
    """把模型输出解析成结构化的一轮。失败抛 DiscussAIError(bad_json/bad_payload)。"""
    text = str(raw or "").strip()
    if not text:
        raise DiscussAIError("bad_json", "模型返回了空内容")
    # 容忍 ```json 围栏与前后废话：取第一个 { 到最后一个 }
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fenced:
        text = fenced.group(1).strip()
    if not text.startswith("{"):
        i, j = text.find("{"), text.rfind("}")
        if i < 0 or j <= i:
            raise DiscussAIError("bad_json", "模型输出里没有 JSON 对象：%s" % text[:120])
        text = text[i:j + 1]
    try:
        payload = json.loads(text)
    except (ValueError, TypeError) as e:
        raise DiscussAIError("bad_json", "JSON 解析失败：%s" % str(e)[:120])
    if not isinstance(payload, dict):
        raise DiscussAIError("bad_payload", "JSON 顶层不是对象")

    body = str(payload.get("text") or "").strip()
    if not body:
        raise DiscussAIError("bad_payload", "缺少 text（这一轮没有要说的话）")
    stance = str(payload.get("stance") or "").strip().lower()
    if stance not in STANCES:
        raise DiscussAIError("bad_payload",
                            "stance 只能是 %s，收到 %r" % ("/".join(STANCES), stance))
    ev = payload.get("evidence")
    if not isinstance(ev, list) or not ev:
        raise DiscussAIError("no_evidence",
                             "evidence 为空 —— 没有引文/依据的判断不算一轮")
    clean_ev = []
    for i, item in enumerate(ev):
        if not isinstance(item, dict):
            raise DiscussAIError("bad_payload", "evidence[%d] 不是对象" % i)
        kind = str(item.get("kind") or "").strip().lower()
        if kind not in EVIDENCE_KINDS:
            raise DiscussAIError("bad_payload",
                                 "evidence[%d].kind 只能是 %s，收到 %r"
                                 % (i, "/".join(EVIDENCE_KINDS), kind))
        quote = str(item.get("quote") or "").strip()
        if kind == "quote" and not quote:
            raise DiscussAIError("bad_payload", "evidence[%d] 是 quote 但没有引文" % i)
        clean_ev.append({"kind": kind, "quote": quote,
                         "why": str(item.get("why") or "").strip(),
                         "name": str(item.get("name") or "").strip()})
    action = payload.get("action") or {}
    if not isinstance(action, dict):
        raise DiscussAIError("bad_payload", "action 不是对象")
    kind = str(action.get("kind") or "none").strip().lower()
    if kind not in ACTION_KINDS:
        raise DiscussAIError("bad_payload",
                             "action.kind 只能是 %s，收到 %r" % ("/".join(ACTION_KINDS), kind))
    target = action.get("target") if isinstance(action.get("target"), dict) else {}
    options = _parse_options(payload.get("options"))
    return {"text": body, "stance": stance, "evidence": clean_ev,
            "decision": str(payload.get("decision") or "").strip(),
            "action": {"kind": kind, "target": target,
                       "why": str(action.get("why") or "").strip()},
            "options": options,
            "needs_author": bool(payload.get("needs_author", True))}


def verify_evidence(payload, chapter, root="."):
    """校验引文能否命中原文。返回 (payload, report)。

    规则（与判定引擎"引句必须能命中原文"同源）：
    - quote 类：整句命中 → verified；否则用前 12 字命中 → verified（尾部截断容错）；
      都不命中 → 标 verified=False；
    - 有 quote 却**一条都没命中** → 抛 missing_quote（整轮拒绝）；
    - 本章没有正文时不比对，但此时不该出现 quote（解析阶段不拦，这里给 report 提示）。
    """
    body, layer = chapter_body(chapter, root)
    nb = _norm(body)
    total = 0
    hit = 0
    items = []
    for ev in payload.get("evidence") or []:
        if ev.get("kind") != "quote":
            row = dict(ev, verified=None)
            auth = _authority_of(ev.get("kind"))
            if auth:
                row["authority"] = auth
            items.append(row)
            continue
        total += 1
        q = _norm(ev.get("quote"))
        ok = bool(nb) and (q in nb if q else False)
        if not ok and nb and len(q) >= QUOTE_FALLBACK_HEAD:
            ok = q[:QUOTE_FALLBACK_HEAD] in nb
        hit += 1 if ok else 0
        row = dict(ev, verified=bool(ok))
        auth = _authority_of(ev.get("kind"))
        if auth:
            row["authority"] = auth
        items.append(row)
    if total and hit == 0:
        raise DiscussAIError(
            "missing_quote",
            "这一轮引的 %d 条原文一条都没在本章正文里找到（正文层：%s）。"
            "引文必须逐字来自原文 —— 已丢弃这一轮，没有记进讨论。"
            % (total, layer or "无正文"),
            quotes=[ev.get("quote") for ev in items if ev.get("kind") == "quote"])
    payload = dict(payload, evidence=items)
    return payload, {"quotes": total, "verified": hit, "body_layer": layer}


def _paragraphs_of(text):
    try:
        from refine_paragraph import split_paragraphs
        paras = split_paragraphs(text) or []
        return [p for p in paras if str(p or "").strip()]
    except Exception:                                          # noqa: BLE001
        return [p.strip() for p in re.split(r"\n\s*\n", str(text or "")) if p.strip()]


def _anchor_in_chapter(ch, needle):
    """quote 在本段的段落锚（chapter + para_index + para_hash）；段内找不到就留空。"""
    paras = _paragraphs_of(ch.get("text") or "")
    nq = _norm(needle)
    idx = None
    for i, p in enumerate(paras):
        np = _norm(p)
        if not np:
            continue
        if np == nq or (nq and nq in np) or (
                len(nq) >= QUOTE_FALLBACK_HEAD and nq[:QUOTE_FALLBACK_HEAD] in np):
            idx = i
            break
    return {"chapter": int(ch.get("chapter") or 0), "para_index": idx,
            "para_hash": discuss_actions.para_hash(paras[idx]) if idx is not None else "",
            "quote": str(needle or "")}


def _find_quote_in_chapters(chapters, quote):
    """跨章找一条 quote；返回命中的章/方法/锚，找不到返回 None。"""
    q = _norm(quote)
    if not q:
        return None
    for ch in chapters or []:
        nb = _norm(ch.get("text") or "")
        method = ""
        needle = ""
        if nb and q in nb:
            method, needle = "exact", str(quote or "")
        elif nb and len(q) >= QUOTE_FALLBACK_HEAD and q[:QUOTE_FALLBACK_HEAD] in nb:
            method, needle = "prefix12", q[:QUOTE_FALLBACK_HEAD]
        if not method:
            continue
        return {"verified": True, "status": "matched", "method": method,
                "layer": ch.get("layer") or "", "body_chars": len(ch.get("text") or ""),
                "reason": "", "chapter": int(ch.get("chapter") or 0),
                "anchor": _anchor_in_chapter(ch, needle)}
    return None


def verify_book_quote(quote, root="."):
    """成稿期书级：一条 quote 是否逐字命中任一章节正文（只读）。"""
    chapters = draft_chapters(root)
    if not chapters:
        return {"verified": False, "status": "no_body", "method": "none",
                "layer": "", "body_chars": 0, "reason": "全书还没有正文", "chapter": None}
    hit = _find_quote_in_chapters(chapters, quote)
    if hit:
        return hit
    return {"verified": False, "status": "unverified", "method": "none",
            "layer": "", "body_chars": sum(len(c.get("text") or "") for c in chapters),
            "reason": "在全书中找不到这句（去空白后仍不命中）", "chapter": None}


def verify_evidence_book(payload, root="."):
    """成稿期书级讨论的证据校验（跨章 quote + 位置锚 + 裁判源标注）。

    - 所有 quote 逐章比对（整句命中，或前 12 字容错）；一条 quote 都没命中 →
      仍抛 `missing_quote`（与章级同一底线）；
    - 每条证据附 `authority {source, rank, label}`（`evidence_authority` 单一来源）；
    - 成稿期给出的 options / 非 none action 必须至少附一条 quote 证据，否则拒。
    """
    chapters = draft_chapters(root)
    total = hit = 0
    any_quote = False
    items = []
    for ev in payload.get("evidence") or []:
        row = dict(ev or {})
        kind = row.get("kind")
        auth = _authority_of(kind)
        if auth:
            row["authority"] = auth
        if kind != "quote":
            row["verified"] = None
            items.append(row)
            continue
        any_quote = True
        total += 1
        res = _find_quote_in_chapters(chapters, row.get("quote"))
        ok = bool(res)
        hit += 1 if ok else 0
        row["verified"] = ok
        if res:
            row.update({
                "status": "matched", "method": res["method"], "chapter_no": res["chapter"],
                "anchor": res["anchor"], "layer": res["layer"],
            })
        else:
            row.update({"status": "unverified", "method": "none",
                        "chapter_no": None, "anchor": None})
        items.append(row)
    if total and hit == 0:
        raise DiscussAIError(
            "missing_quote",
            "这一轮引的 %d 条原文一条都没在全书中找到。"
            "引文必须逐字来自已载入的章节正文 —— 已丢弃这一轮，没有记进讨论。"
            % total,
            quotes=[ev.get("quote") for ev in items if ev.get("kind") == "quote"])
    action = payload.get("action") or {}
    needs_quote = bool(payload.get("options")) or str(action.get("kind") or "none") != "none"
    if needs_quote and not any_quote:
        raise DiscussAIError(
            "missing_quote",
            "成稿期书级讨论给出了改法/动作，却没有任何 `quote` 证据 —— "
            "每个改法至少附一条逐字来自正文的 quote，已丢弃这一轮。")
    out = dict(payload, evidence=items)
    report = {
        "scope": "book_draft", "quotes": total, "verified": hit,
        "chapters": len(chapters), "body_chars": sum(len(c.get("text") or "") for c in chapters),
        "authority_rule": "已发表正文 > 设定词条 > 年表 > 本书旧稿",
    }
    return out, report


# ---------------------------------------------------------------- 执行
def _render_messages_for_task(messages) -> str:
    """把 messages 摊成任务书里的可读段落（自任务模式给外部执行方看）。"""
    label = {"system": "【系统规则】", "user": "【作者 / 本轮指令】",
             "assistant": "【AI 上一轮】"}
    parts = []
    for m in messages or []:
        parts.append("%s\n\n%s" % (label.get(m.get("role"), m.get("role")),
                                   str(m.get("content") or "")))
    return "\n\n---\n\n".join(parts)


def emit_self_task(chapter, topic, hint="", root=".", cfg=None):
    """`engine: self` 下出讨论轮的任务书（零 token）。返回任务书路径。

    为什么要有（D4）：self 引擎的承诺是"程序不调用任何模型"。讨论轮要模型，
    这条路径就必须退化成**任务书**，而不是抛 500 或者偷偷按量跑。
    执行方（作者或外部 agent）把 JSON 写到 `<主题>.ai.json`，再点一次
    "让 AI 说这一轮"，`settle_self` 会把它收编成正式的一轮。
    """
    chapter = discussion.scope_value(chapter)
    messages, meta = build_messages(chapter, topic, hint, root, cfg)
    _book_draft = meta.get("scope") == "book_draft"
    _quote_where = ("上面的已载入章节正文里（可跨章）" if _book_draft
                    else "上面的本章正文里")
    out = discussion.ai_payload_path(chapter, topic, root)
    slug = re.sub(r"[\\/:*?\"<>|\s]+", "-", str(topic or "讨论")).strip("-.")[:40] or "讨论"
    p = Path(root) / SELF_TASK_DIR / ("discuss_%s_%s.md" % (discussion.scope_key(chapter), slug))
    body = [
        "# 自任务：%s讨论“%s”的 AI 发言" % (discussion.scope_label(chapter), topic),
        "",
        "> 这是 `engine: self` 下生成的任务书 —— 墨坊**没有**调用任何模型。",
        "> 你把下面的请求交给任意模型执行，把它的 JSON 输出写到第 3 节指定的路径，",
        "> 再回到界面点一次“让 AI 说这一轮”，它就会被收编成正式的一轮。",
        "",
        "## 一、请求（原样交给模型）",
        "",
        _render_messages_for_task(messages),
        "",
        "## 二、输出要求",
        "",
        "只输出**一个 JSON 对象**（不要解释文字、不要 markdown 代码块），字段：",
        "",
        "```",
        '{',
        '  "text": "这一轮要说的话（作者会原样读到）",',
        '  "stance": "push | question | concede | summarize",',
        '  "evidence": [{"kind": "quote", "quote": "正文里逐字存在的句子", "why": "..."}],',
        '  "decision": "想让作者定的事（可空串）",',
        '  "action": {"kind": "none | suggest_edit | rewrite_chapter | refine_paragraph",',
        '             "target": {}, "why": ""},',
        '  "options": [',
        '    {"id": "A", "label": "改法的名字",',
        '     "diff4": {"剧情": "…", "角色": "…", "伏笔账": "…", "代价": "…"},',
        '     "risk_flags": [], "insufficient_basis": false}',
        '  ],',
        '  "needs_author": true',
        '}',
        "```",
        "",
        "硬要求：`evidence` 至少一条；`kind` 为 quote 时，`quote` 必须**逐字**出现在",
        _quote_where + "；不要写 `round` 字段（服务端回填）。",
        "`options` 可省略；写就必须 2–4 条、每条 `diff4` 四个键（剧情 / 角色 / 伏笔账 / 代价）齐全。",
        "",
        "## 三、写到哪",
        "",
        "```",
        out.as_posix(),
        "```",
        "",
        "## 四、写完怎么放行",
        "",
        "回到“章节 → 讨论”，选中这个讨论，再点一次“让 AI 说这一轮”。",
        "墨坊会校验引文能不能命中原文 —— 一条都对不上就不会收编（并说清原因）。",
        "",
        "## 五、上下文备注",
        "",
        "- 正文层：%s（%d 字）" % (meta.get("body_layer") or "无正文", meta.get("body_chars") or 0),
        "- 带上的历史轮数：%s" % meta.get("history"),
        "- 省略的轮次：%s" % (meta.get("omitted_rounds") or "无"),
        "",
    ]
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("\n".join(body), encoding="utf-8")
    return p


def settle_self(chapter, topic, root=".", cfg=None):
    """把自任务模式下的 `<主题>.ai.json` 收编成正式一轮。

    返回结果 dict；没有待收编的产物返回 None；产物不合格抛 DiscussAIError
    （**校验口径与真跑同一份**：preview 与真跑不能各判各的）。
    """
    chapter = discussion.scope_value(chapter)
    p = discussion.ai_payload_path(chapter, topic, root)
    if not p.exists():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (ValueError, OSError) as e:
        raise DiscussAIError("bad_json", "任务书里写的结果不是合法 JSON（%s）：%s"
                             % (p.as_posix(), str(e)[:120]))
    if not isinstance(data, dict):
        raise DiscussAIError("bad_payload", "任务书里写的结果不是一个 JSON 对象：%s"
                             % p.as_posix())
    if data.get("settled"):
        return None
    payload = parse_turn(json.dumps(data, ensure_ascii=False))
    from utils import discuss_context as _dc
    payload, report = _dc.for_chapter(chapter, root).verify_payload(payload, root)
    n = discussion.append_round(chapter, topic, "ai", payload["text"], root=root)
    payload["round"] = n
    # 收编的这一轮同样要落"C5 建议"——否则 self 模式下 AI 说了改哪里，界面上永远
    # 只有一个"none"，作者还得自己找段落。判据与真跑同一份（record_suggestion）。
    try:
        suggestion = discuss_actions.record_suggestion(chapter, topic, payload, root=root)
    except Exception as e:                                     # noqa: BLE001
        print("[discuss_ai] ⚠ 建议写入失败（这一轮照常收编）：%s" % e)
        suggestion = None
    try:
        discuss_actions.record_options(chapter, topic, payload, root=root)
    except Exception as e:                                     # noqa: BLE001
        print("[discuss_ai] ⚠ 多方案写入失败（这一轮照常收编）：%s" % e)
    data.update({"settled": True, "round": n, "verify": report,
                 "settled_at": time.strftime("%Y-%m-%dT%H:%M:%S")})
    try:
        discussion._write_json(p, data)
    except Exception:                                          # noqa: BLE001
        print("[discuss_ai] ⚠ 收编后回写产物失败（讨论稿已落）：%s" % p.as_posix())
    return {"round": n, "text": payload["text"], "verify": report,
            "mode": "self", "settled": True}


# ---------------------------------------------------------------- 执行
def _truncated_path(chapter, topic, root=".") -> Path:
    stem = re.sub(r"[\\/:*?\"<>|\s]+", "-", str(topic or "讨论")).strip("-.")[:40] or "讨论"
    return Path(root) / TRUNCATED_DIR / ("discuss_%s_%s_%s.txt"
                                         % (discussion.scope_key(chapter), stem,
                                            time.strftime("%Y%m%d_%H%M%S")))


def save_truncated(chapter, topic, text, reason, root=".") -> Path:
    """残片隔离落盘：不算一轮，但绝不能静默丢掉（作者要能看见 AI 说到哪被打断）。"""
    p = _truncated_path(chapter, topic, root)
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("# 讨论 AI 轮残片（%s）\n# %s · %s\n# %s\n\n%s\n"
                     % (reason, discussion.scope_label(chapter), topic or "",
                        time.strftime("%Y-%m-%dT%H:%M:%S"),
                        str(text or "")),
                     encoding="utf-8")
    except OSError:
        return p
    return p


#: 会话级记账的 run_id（C10，2026-11-16）。讨论轮不属于任何一次 orchestrator run，
#: 但成本必须看得见 —— 用固定 run_id + stage="discuss" 落进 cost_log，
#: `cost_report --by-stage` 会单独列出来。不改 `CostTracker.record` 的旧签名
#: （老调用点零改动是既有纪律）。
DISCUSS_RUN_ID = "discuss"


def record_cost(chapter, usage, model="", provider=None, root="."):
    """把这一轮的花费记进 `logs/runs.db`（C10）。失败只留痕，不影响讨论。

    为什么记账失败不能让这一轮失败：讨论稿已经落了，作者看得见那句话；
    为了一个统计数字把整轮判失败，等于用账本毁掉正文。
    """
    usage = usage or {}
    tin = int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0)
    tout = int(usage.get("completion_tokens") or usage.get("output_tokens") or 0)
    if tin <= 0 and tout <= 0:
        return None
    cache_read = 0
    try:
        from utils.llm_client import extract_cache_read_tokens
        cache_read = int(extract_cache_read_tokens(usage) or 0)
    except Exception:                                          # noqa: BLE001
        cache_read = int(usage.get("cache_read_tokens") or 0)
    try:
        from utils.cost_tracker import CostTracker
        from utils.db import RunDB
        db = RunDB(str(Path(root) / "logs" / "runs.db"))
        try:
            cost = CostTracker(db)
            ch_no = 0 if discussion.is_book_scope(chapter) else int(chapter)
            cost.record(DISCUSS_RUN_ID, "discuss", ch_no, tin, tout,
                        model=model or None, provider=provider, cache_read=cache_read)
            return cost.estimate_cost_yuan(tin, tout, model=model or None,
                                           provider=provider, cache_read=cache_read)
        finally:
            db.close()
    except Exception as e:                                     # noqa: BLE001
        print("[discuss_ai] ⚠ 讨论轮记账失败（这一轮照常算数）：%s" % e)
        return None


def call_model(client, messages, on_chunk=None, stop_flag=None, max_tokens=None):
    """单发一次。返回 (text, usage, model, finish, streaming)。

    优先流式（可中断）；没有流式接口就整块回放（**不可中断**，如实告警）。
    `streaming=False` 会一路带到界面上 —— 那种引擎下按"让 AI 闭嘴"是按不停的，
    不说清楚就是骗人。
    """
    mt = int(max_tokens or MAX_OUTPUT_TOKENS)
    stream = getattr(client, "_post_chat_stream", None)
    if callable(stream):
        text, usage, model, finish = stream(messages, max_tokens=mt,
                                           on_chunk=on_chunk, stop_flag=stop_flag)
        return text, usage, model, finish, True
    print("[discuss_ai] WARN 该客户端没有流式接口 → 这一轮中途停不下来（会等它整块返回）")
    text, usage, model, finish = client._post_chat(messages, max_tokens=mt)
    if on_chunk and text:
        on_chunk(text)
    return text, usage, model, finish, False


def run_turn(client, chapter, topic, hint="", root=".", cfg=None,
             on_chunk=None, stop_flag=None):
    """跑一轮 AI 发言：装配 → 调用 → 解析 → 校验 → 落盘。返回结果 dict。

    失败一律抛 DiscussAIError（带 kind）；**任何失败都不写讨论稿**。
    """
    chapter = discussion.scope_value(chapter)
    topic = str(topic or "").strip()
    if not topic:
        raise DiscussAIError("bad_payload", "topic 必填")
    md, _js = discussion.thread_paths(chapter, topic, root)
    if not md.exists():
        raise DiscussAIError("bad_payload", "没有这个讨论：%s" % md.as_posix())

    messages, meta = build_messages(chapter, topic, hint, root, cfg)
    if stop_flag and stop_flag():
        raise DiscussAIError("stopped", "还没开始就被停掉了")

    try:
        text, usage, model, finish, streaming = call_model(
            client, messages, on_chunk=on_chunk, stop_flag=stop_flag)
    except DiscussAIError:
        raise
    except Exception as e:                                     # noqa: BLE001
        raise DiscussAIError("model_error", "%s: %s" % (type(e).__name__, str(e)[:200]))

    if stop_flag and stop_flag():
        p = save_truncated(chapter, topic, text, "作者停下", root=root)
        raise DiscussAIError("stopped",
                             "这一轮被作者停下（已生成 %d 字，没有记进讨论；残片 %s）"
                             % (len(str(text or "")), p.as_posix()),
                             truncated_path=p.as_posix())
    if str(finish or "") == "length":
        p = save_truncated(chapter, topic, text, "被 max_tokens 截断", root=root)
        raise DiscussAIError("truncated",
                             "模型输出被 token 上限截断，这一轮没说完（残片 %s）"
                             % p.as_posix(), truncated_path=p.as_posix())

    payload = parse_turn(text)
    from utils import discuss_context as _dc
    payload, report = _dc.for_chapter(chapter, root).verify_payload(payload, root)

    n = discussion.append_round(chapter, topic, "ai", payload["text"], root=root)
    payload.update({"round": n, "model": model or "", "usage": usage or {},
                    "finish_reason": finish or "", "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                    "verify": report})
    # C5（2026-11-16）：action 落成**建议**（不触发任何调用）。round 已回填，
    # 建议里能对上"是哪一轮说的"。
    # 建议是"给程序消费"的附带品：写不进去不该让这一轮失败（讨论稿已落），
    # 但必须留痕 —— 静默丢掉等于 AI 说了"该改这里"而界面上永远空着。
    try:
        suggestion = discuss_actions.record_suggestion(chapter, topic, payload, root=root)
    except Exception as e:                                     # noqa: BLE001
        print("[discuss_ai] ⚠ 建议写入失败（这一轮照常算数）：%s" % e)
        suggestion = None
    try:
        discuss_actions.record_options(chapter, topic, payload, root=root)
    except Exception as e:                                     # noqa: BLE001
        print("[discuss_ai] ⚠ 多方案写入失败（这一轮照常算数）：%s" % e)
    # C10（2026-11-16）：会话级记账（run_id/stage 都是 discuss）。
    spent = record_cost(chapter, usage, model=model or "",
                        provider=getattr(client, "provider", None), root=root)
    payload["cost_yuan"] = spent
    try:
        discussion._write_json(discussion.ai_payload_path(chapter, topic, root), payload)
    except Exception:                                          # noqa: BLE001
        # 结构化产物是"给程序消费"的，写不进去不该让这一轮失败（md 已落）
        print("[discuss_ai] ⚠ AI 轮结构化产物写入失败：%s"
              % discussion.ai_payload_path(chapter, topic, root))
    # C11（2026-11-16）：压的是**更早的**轮次，最近 keep 轮原文留着。
    compressed = compress_if_needed(chapter, topic, root=root, cfg=cfg)
    return {"round": n, "text": payload["text"], "stance": payload["stance"],
            "evidence": payload["evidence"], "action": payload["action"],
            "options": payload.get("options") or [],
            "decision": payload["decision"], "model": payload["model"],
            "usage": payload["usage"], "verify": report, "meta": meta,
            "suggestion": suggestion, "cost_yuan": spent,
            "compressed": compressed,
            "streaming": bool(streaming)}
