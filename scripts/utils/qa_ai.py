# -*- coding: utf-8 -*-
"""写作讨论问答 · AI 出题 / 重摆（问卷 1230 D3=B，2026-12-30）。

## 做什么

- `generate_deck`：读当前书（总则 + 设定集 + 大纲 + 规格书 + 书级讨论 + 批评/驳回账
  + 已有问答）→ 提示词 `prompts/discuss_qa.md` → 模型输出 JSON 题面 → 过
  `qa.validate_deck_spec`（缺字段/无出处即拒）→ 去重（与已有问答重复的题丢弃并列
  `dropped`）→ `qa.save_deck` 落 `data/qa/decks/`（总则落 `data/preferences/`）。
- `repose_question`：为一道题“再摆几个”/ 撕题反问后**重出一版**：提示词
  `prompts/discuss_qa_repose.md` → 新选项/新题干 → 旧版归档进 `variants[]`、当场替换
  题面字段 → 写回 deck。

## 问卷答案口径（D3 / D5）

- **只由 AI 出题**，不做作者手写题面入口（用户原话“作者手写题无意义，自己都知道题了直说就行”）；
- **每次出题必须带出处**：`src` 缺 / 没指名来源类型（讨论/设定/大纲/规格书/总则/批评/驳回/章）
  → 这道卷不落盘（`qa.validate_deck_spec`）；
- **已答的题不要重问**：与已有问答（本书 + 总则，任何状态）题干重复的题预过滤丢弃；
- **题量**：不再 ≤6；`count` 1..80/卷（`qa.MAX_QUESTIONS`），多出几卷累计可到几百。

## 引擎 / 失败口径

- client 由调用方注入（`api._client_for_env`，`engine: dsh` 唯一跑法；测试可注 FakeClient/桩）；
- `self` 引擎不调模型 → 调用方前置拒（`NEEDS_MODEL_ENDPOINTS`）；
- `finish_reason == "length"` / 被停 / 空输出 / 不是 JSON / 不合规 → 一律**不落盘**，
  抛 `QaAIError`（带 kind 与 issues）；
- 没有失败重试自动吞掉（重试 = 再花一次钱；由作者点“再出一卷”决定）。

## 边界

- 不改正文、不改设定集/大纲；不做“自动把答案变成约束”（那是 D6=B 的作者本人点并进）；
- 不读取方寸 task-data / 不调方寸工具。

判据：`tests/unit/test_qa.py`（桩 client 覆盖生成/拒收/去重/重摆）、`tests/http/test_qa_api.py`。
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from utils import qa
from utils.file_io import read_text
from utils.validator import parse_llm_json

PROMPT_DECK = "discuss_qa.md"
PROMPT_REPOSE = "discuss_qa_repose.md"
MAX_OUTPUT_TOKENS = 32000
CONTEXT_LIMIT = 18000
EXISTING_LIMIT = 6000

_FM_RE = re.compile(r"^---\s*\n.*?\n---\s*\n", re.S)


class QaAIError(Exception):
    """可读的 AI 出题错误（域模块转 4xx/5xx，不吞成 500）。"""

    def __init__(self, kind, message, issues=None):
        super().__init__(str(message))
        self.kind = str(kind or "model_error")
        self.issues = list(issues or [])


# ---------------------------------------------------------------- 基础
def _clip(text, limit):
    s = str(text or "").strip()
    if len(s) <= int(limit):
        return s
    return s[:int(limit)] + "\n（截断：原文 %d 字，只给前 %d 字）" % (len(s), int(limit))


def _read_json_rel(root, rel):
    p = Path(root) / rel
    if not p.is_file():
        return None, "读不到 %s" % str(rel).replace("\\", "/")
    try:
        return json.loads(read_text(p)), ""
    except Exception as e:                                     # noqa: BLE001
        return None, "%s 读不出（%s: %s）" % (str(rel).replace("\\", "/"),
                                             type(e).__name__, str(e)[:100])


def load_prompt(root=".", name=PROMPT_DECK, variables=None):
    """读 `prompts/<name>`（先 `root/prompts` 再 cwd 的 `prompts/`），去 frontmatter + 填变量。"""
    path = None
    for cand in (Path(root) / "prompts" / name, Path("prompts") / name):
        if cand.is_file():
            path = cand
            break
    if path is None:
        raise QaAIError("model_error", "提示词模板缺失：prompts/" + str(name)
                        + "（在 %s/prompts 与 ./prompts 都找不到）" % str(root))
    text = read_text(path)
    body = _FM_RE.sub("", text, count=1) if text.startswith("---") else text
    for k, v in (variables or {}).items():
        body = body.replace("{{" + k + "}}", str(v))
    return body


# ---------------------------------------------------------------- 上下文（缺什么说什么、截断有标注）
def digest_general(root=".", limit=4000):
    """跨书总则：已锁定的偏好/品味（data/preferences）。"""
    parts = []
    for d in qa.list_decks(root, "general"):
        if not d.get("ok"):
            parts.append("- [读不出] %s：%s" % (d.get("id"), d.get("error")))
            continue
        try:
            r = qa.read_deck(root, "general", d["id"])
        except Exception as e:                                 # noqa: BLE001
            parts.append("- [读不出] %s：%s" % (d.get("id"), str(e)[:100]))
            continue
        locked = r["summary"]["locked"]
        if not locked:
            parts.append("- 总则卷《%s》：%d 题，还没有已定答案"
                         % (d.get("title") or d.get("id"), d.get("total") or 0))
            continue
        for row in locked:
            ans = row.get("answer") or {}
            val = (("%s. %s" % (ans.get("k") or "", ans.get("option_t") or "")).strip()
                   if ans.get("kind") == "pick" else str(ans.get("text") or ""))
            parts.append("- %s → %s（总则卷《%s》）"
                         % (row.get("ask") or row.get("qid"), val, d.get("title") or d.get("id")))
    if not parts:
        return "（data/preferences 下还没有总则问答 —— 作者跨书偏好/品味暂时没有书面来源）"
    return _clip("\n".join(parts), limit)


def digest_setting(root=".", limit=3200):
    data, err = _read_json_rel(root, "data/setting/setting.json")
    if data is None:
        return "（没有设定集：%s）" % err
    if not isinstance(data, dict):
        return "（setting.json 顶层不是对象）"
    lines = []
    chars = data.get("characters")
    if isinstance(chars, list) and chars:
        lines.append("人物：")
        for c in chars[:60]:
            if not isinstance(c, dict):
                continue
            name = str(c.get("name") or "?").strip() or "?"
            role = str(c.get("role") or c.get("identity") or c.get("title") or "").strip()
            traits = c.get("traits") if isinstance(c.get("traits"), dict) else {}
            extra = []
            if traits:
                extra.append("人设：" + "；".join(
                    "%s=%s" % (k, str(v)[:40]) for k, v in list(traits.items())[:5]))
            desc = str(c.get("description") or c.get("notes") or "").strip()
            if desc:
                extra.append(desc[:100])
            lines.append("- %s%s%s" % (
                name, ("（" + role + "）") if role else "",
                (" " + " ".join(extra)) if extra else ""))
    else:
        lines.append("（设定集里还没有人物条目）")
    world = data.get("world")
    if isinstance(world, dict):
        for bucket, items in world.items():
            if not isinstance(items, list) or not items:
                continue
            names = []
            for it in items[:40]:
                if isinstance(it, dict):
                    nm = str(it.get("name") or it.get("title") or "").strip()
                    ds = str(it.get("description") or it.get("desc") or "").strip()[:60]
                    if nm:
                        names.append(nm + (("（" + ds + "）") if ds else ""))
                elif isinstance(it, str) and it.strip():
                    names.append(it.strip()[:60])
            if names:
                lines.append("%s：%s" % (bucket, "；".join(names)))
    return _clip("\n".join(lines), limit)


def digest_outline(root=".", limit=3200):
    parts = []
    gp = Path(root) / "data" / "outline" / "global.md"
    if gp.is_file():
        try:
            parts.append("整体大纲（前 1500 字）：\n" + _clip(read_text(gp), 1500))
        except Exception as e:                                 # noqa: BLE001
            parts.append("（整体大纲读不出：%s）" % str(e)[:80])
    else:
        parts.append("（没有整体大纲：data/outline/global.md 读不到）")
    cd = Path(root) / "data" / "outline" / "chapters"
    if cd.is_dir():
        files = sorted(cd.glob("*.md"))
        if files:
            lines = ["逐章大纲："]
            for p in files[:40]:
                try:
                    txt = read_text(p)
                except Exception:                              # noqa: BLE001
                    continue
                lines.append("- %s：%s" % (p.stem, _clip(txt, 220)))
            parts.append("\n".join(lines))
        else:
            parts.append("（data/outline/chapters 下没有逐章大纲）")
    else:
        parts.append("（没有逐章大纲目录：data/outline/chapters 读不到）")
    return _clip("\n\n".join(parts), limit)


def digest_spec(root=".", limit=2000):
    data, err = _read_json_rel(root, "data/spec/spec.json")
    if data is None:
        return "（没有规格书：%s）" % err
    if not isinstance(data, dict):
        return "（spec.json 顶层不是对象）"
    brain = data.get("brain") if isinstance(data.get("brain"), dict) else {}
    lines = []
    for k in ("premise", "genre", "audience"):
        v = brain.get(k)
        if isinstance(v, str) and v.strip():
            lines.append("- %s：%s" % (k, _clip(v, 120)))
    for k in ("rules", "taboos", "voice", "plant", "payoff", "authority"):
        v = brain.get(k)
        if isinstance(v, list) and v:
            lines.append("- %s：%s" % (k, "；".join(_clip(x, 80) for x in v[:12])))
    if lines:
        return _clip("规格书（brain）：\n" + "\n".join(lines), limit)
    answers = data.get("answers")
    if isinstance(answers, dict) and answers:
        return _clip("规格书 answers：" + json.dumps(answers, ensure_ascii=False)[:limit - 20], limit)
    return "（规格书里 brain / answers 都是空的）"


def digest_discuss(root=".", limit=4500):
    d = Path(root) / "data" / "discuss" / "book"
    if not d.is_dir():
        return "（没有书级讨论目录：data/discuss/book 读不到）"
    parts = []
    for js in sorted(d.glob("*.json")):
        if js.name.endswith(".actions.json"):
            continue
        try:
            data = json.loads(read_text(js))
        except Exception:                                      # noqa: BLE001
            continue
        if not isinstance(data, dict):
            continue
        topic = str(data.get("topic") or js.stem)
        status = str(data.get("status") or "open")
        cons = data.get("constraints") if isinstance(data.get("constraints"), dict) else {}
        head = "- 《%s》 状态=%s 轮次=%s" % (topic, status, data.get("rounds") or 0)
        if cons:
            bits = ["%s×%d" % (k, len(v)) for k, v in cons.items() if isinstance(v, list) and v]
            if bits:
                head += " 约束：" + "/".join(bits)
        md = js.with_suffix(".md")
        if status != "decided" and md.is_file():
            try:
                txt = read_text(md)
            except Exception:                                  # noqa: BLE001
                txt = ""
            if str(txt).strip():
                head += "\n  最近讨论（后 1200 字）：\n  " + _clip(
                    txt[-1200:], 1200).replace("\n", "\n  ")
        parts.append(head)
    if not parts:
        return "（data/discuss/book 下没有书级讨论）"
    return _clip("\n".join(parts), limit)


def digest_ledgers(root=".", limit=3000):
    parts = []
    try:
        from utils import critique_map
        txt = critique_map.for_prompt(root=str(root), max_chars=1500, book=None)
        if txt and str(txt).strip():
            parts.append(str(txt).strip())
    except Exception as e:                                     # noqa: BLE001
        parts.append("（批评账读不出：%s）" % str(e)[:100])
    try:
        from utils import dislike_ledger
        txt2 = dislike_ledger.for_prompt(root=str(root), limit=15, max_chars=1200)
        if txt2 and str(txt2).strip():
            parts.append(str(txt2).strip())
    except Exception as e:                                     # noqa: BLE001
        parts.append("（驳回账读不出：%s）" % str(e)[:100])
    return _clip("\n".join(parts) if parts else "（批评账 / 驳回账都还没有条目）", limit)


def existing_questions(root=".", scope="book"):
    """已有问答（本书 + 总则都算，防重问）。返回 `[{scope, deck, deck_title, qid, ask, state, answer}]`。"""
    rows = []
    for sc in ("book", "general"):
        for d in qa.list_decks(root, sc):
            if not d.get("ok"):
                continue
            try:
                r = qa.read_deck(root, sc, d["id"])
            except Exception:                                  # noqa: BLE001
                continue
            for q in r["deck"].get("questions") or []:
                ans = q.get("answer") or {}
                rows.append({
                    "scope": sc, "deck": d["id"], "deck_title": d.get("title") or d["id"],
                    "qid": q.get("id"), "ask": q.get("ask") or "",
                    "state": q.get("state") or "open",
                    "answer": (ans.get("option_t") if ans.get("kind") == "pick"
                               else str(ans.get("text") or "")),
                })
    return rows


_STATE_LABEL = {"pick": "已选", "amend": "已改一句", "reject": "已否", "askback": "已撕题反问",
                "skip": "跳过", "self": "作者自判不再问", "open": "未答"}


def existing_digest(root=".", limit=EXISTING_LIMIT):
    rows = existing_questions(root)
    if not rows:
        return "（还没有已有问答）"
    parts = []
    for r in rows:
        line = "- [%s] %s %s：%s" % (
            _STATE_LABEL.get(r["state"], r["state"]),
            "总则" if r["scope"] == "general" else "本书", r["qid"],
            _clip(r["ask"], 110))
        if str(r.get("answer") or "").strip():
            line += "（%s）" % _clip(r["answer"], 70)
        parts.append(line)
    return _clip("\n".join(parts), limit)


def build_context(root=".", scope="book"):
    """拼出给模型的材料块（各节缺什么说什么、截断有标注；总限长 `CONTEXT_LIMIT`）。"""
    scope = qa.check_scope(scope)
    sections = [("作者总则（跨书偏好 / 品味）", digest_general(root, 4000))]
    if scope == "book":
        sections += [
            ("设定集（人物 / 世界）", digest_setting(root)),
            ("大纲（整体 + 逐章）", digest_outline(root)),
            ("规格书（brain）", digest_spec(root)),
            ("书级讨论（未定稿优先，近轮）", digest_discuss(root)),
            ("批评账 / 驳回账", digest_ledgers(root)),
        ]
    else:
        sections.append((
            "总则范围说明",
            "这是跨书总则：只问作者通用的写作偏好 / 品味 / 底线，"
            "不针对某一本书的具体情节、人名或设定（那些属于书内问答）。"))
    lines = []
    for title, body in sections:
        lines.append("### " + title)
        lines.append(str(body).strip() if str(body).strip() else "（这一节没有内容）")
    return _clip("\n\n".join(lines), CONTEXT_LIMIT)


# ---------------------------------------------------------------- 模型调用 / 出题
def _call(client, messages, max_tokens=MAX_OUTPUT_TOKENS):
    if client is None:
        raise QaAIError("model_error",
                        "没有可用的模型客户端（engine: self 不调模型 —— 问答出题需要能跑模型的引擎）")
    try:
        text, usage, model, finish = client._post_chat(messages, max_tokens=int(max_tokens))
    except Exception as e:                                     # noqa: BLE001
        raise QaAIError("model_error", "模型调用失败（%s: %s）"
                        % (type(e).__name__, str(e)[:180]))
    if str(finish or "") == "length":
        raise QaAIError("truncated", "模型输出被 token 上限截断（finish_reason=length）"
                                     " —— 这卷不完整，不落盘")
    if str(finish or "") == "stopped":
        raise QaAIError("truncated", "模型调用被停止 —— 不落盘")
    if not str(text or "").strip():
        raise QaAIError("empty", "模型没有返回任何内容")
    data = parse_llm_json(text)
    if data is None:
        raise QaAIError("invalid_output",
                        "模型返回不是可解析的 JSON；尾部：" + str(text)[-140:])
    if isinstance(data, list):
        data = {"questions": data}
    if not isinstance(data, dict):
        raise QaAIError("invalid_output",
                        "模型返回的 JSON 顶层不是对象；尾部：" + str(text)[-140:])
    return data, dict(usage or {}), str(model or "")


def _scope_label(scope):
    return ("本书（写作讨论页当前这本书）" if scope == "book"
            else "总则（跨书偏好 / 品味，不针对某一本书）")


def generate_deck(root=".", scope="book", count=20, mode="batch", topic="", *, client=None):
    """AI 出一卷题（D3=B）。返回 `{ok, deck, dropped, usage, model, count}`；失败抛 QaAIError。"""
    scope = qa.check_scope(scope)
    mode = str(mode or "batch").strip().lower()
    if mode not in qa.MODES:
        raise QaAIError("bad_request", "mode 只能是 batch（按卷）或 step（逐题）")
    try:
        count = int(count)
    except (TypeError, ValueError):
        count = 20
    count = max(1, min(count, qa.MAX_QUESTIONS))
    topic = str(topic or "").strip()

    prompt_body = load_prompt(root, PROMPT_DECK, {
        "scope_label": _scope_label(scope),
        "count": count,
        "topic": topic or "（未指定）",
        "context": build_context(root, scope),
        "existing": existing_digest(root),
    })
    data, usage, model = _call(client, [{"role": "system", "content": prompt_body}])

    # 预去重：与已有问答重复（本书 + 总则，任何状态）或卷内重复的题丢弃（不浪费其余题）
    existing_map = {}
    for r in existing_questions(root):
        key = qa._ask_key(r["ask"])
        if key and key not in existing_map:
            existing_map[key] = "%s %s:%s" % ("总则" if r["scope"] == "general" else "本书",
                                              r["deck"], r["qid"])
    raw_qs = data.get("questions")
    dropped = []
    if isinstance(raw_qs, list):
        kept, seen = [], set()
        for i, rq in enumerate(raw_qs):
            ask = qa._clean(rq.get("ask")) if isinstance(rq, dict) else ""
            key = qa._ask_key(ask)
            if key and key in existing_map:
                dropped.append({"index": i + 1, "ask": ask[:80],
                                "why": "与已有问答重复（%s）" % existing_map[key]})
                continue
            if key and key in seen:
                dropped.append({"index": i + 1, "ask": ask[:80], "why": "卷内重复"})
                continue
            if key:
                seen.add(key)
            kept.append(rq)
        data = dict(data)
        data["questions"] = kept
        if not kept:
            raise QaAIError("invalid_output",
                            "模型出的题全部与已有问答重复（%d 道已丢弃）" % len(dropped),
                            issues=[d["why"] for d in dropped[:5]])

    deck, issues = qa.validate_deck_spec(
        data, scope, default_title=("总则问答" if scope == "general" else "写作问答"))
    if issues:
        raise QaAIError("invalid_output",
                        "AI 出的题不合规（未落盘）：" + "；".join(issues[:5]), issues=issues)
    saved = qa.save_deck(root, scope, deck, mode=mode,
                         source={"by": "ai", "model": model, "usage": usage, "topic": topic})
    return {"ok": True, "deck": saved, "dropped": dropped,
            "usage": usage, "model": model, "count": count}


def repose_question(root=".", scope="book", deck_id="", qid="", tip="", *, client=None):
    """为一道题“再摆几个”/ 撕题反问后重出一版（旧版归档进 `variants[]`）。"""
    scope = qa.check_scope(scope)
    deck = qa.load_deck(root, scope, deck_id)
    _idx, q = qa._find_question(deck, qid)
    qid = str(q.get("id"))
    tip = str(tip or "").strip()
    q_view = {k: q.get(k) for k in ("id", "nav", "ask", "now", "options",
                                    "opinion", "notAnswer", "line", "src", "look")}
    prompt_body = load_prompt(root, PROMPT_REPOSE, {
        "scope_label": _scope_label(scope),
        "reason": tip or "（没写具体理由：作者只想看另一版选项）",
        "question": json.dumps(q_view, ensure_ascii=False, indent=2),
        "context": build_context(root, scope),
        "existing": existing_digest(root),
    })
    data, usage, model = _call(client, [{"role": "system", "content": prompt_body}])
    payload = data.get("question")
    if not isinstance(payload, dict):
        raise QaAIError("invalid_output",
                        "模型返回里没有 question 对象；尾部："
                        + json.dumps(data, ensure_ascii=False)[-140:])
    normalized = {k: payload.get(k) for k in
                  ("nav", "ask", "now", "options", "opinion", "notAnswer",
                   "line", "src", "look")}
    normalized["id"] = qid
    clean, issues = qa.validate_deck_spec(
        {"title": deck.get("title") or "写作问答", "questions": [normalized]},
        scope, default_title=deck.get("title") or "写作问答")
    if issues:
        raise QaAIError("invalid_output",
                        "重出的题不合规（未写盘）：" + "；".join(issues[:5]), issues=issues)
    nq = clean["questions"][0]

    archived = {k: q.get(k) for k in ("id", "nav", "ask", "now", "options",
                                      "opinion", "notAnswer", "line", "src", "look")}
    archived["archived_at"] = qa._now()
    variants = list(q.get("variants") or [])
    archived["variant_no"] = len(variants) + 1
    variants.append(archived)
    q["variants"] = variants
    for k in ("ask", "now", "options", "opinion", "notAnswer", "line", "src", "look"):
        q[k] = nq[k]
    if nq.get("nav"):
        q["nav"] = nq["nav"]
    q["variant_count"] = len(variants) + 1
    qa.write_deck_obj(root, scope, deck)
    return {"ok": True, "deck": deck_id, "qid": qid, "question": q,
            "variant": q["variant_count"], "usage": usage, "model": model}
