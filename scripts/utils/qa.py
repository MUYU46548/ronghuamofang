# -*- coding: utf-8 -*-
"""写作讨论问答（Q&A ledger，2026-12-30 · 问卷 1230 已拍板）。

## 它是什么

写作讨论页里的一套**自己的**问答：AI 读当前书（讨论未决项 / 设定 / 大纲 /
规格书 / 批评与驳回账 / 已答问答）出**带选项、带代价、带验收线**的题；作者用
六态作答（点选 / 改一句 / 否定 / 撕题反问 / 跳过 / 自判）；每答一题留一条
带时间的记录；答完可一键并进书级讨论定稿或规格书。

**记录只存墨坊自己的盘上**（不读不写方寸 task-data，不调方寸 qn/plan 工具）。
数据布局（唯一真源，`--root` 生效）：

    data/qa/                        书内（switch_book.ITEMS 含 qa，换书随书走）
      decks/<deck_id>.json          题面（title / scope / mode / questions[]）
      answers/<deck_id>.json        答案 + 作答过程（append-only history）
    data/preferences/               总则（跨书，**不在** ITEMS，换书不搬）
      decks/<deck_id>.json
      answers/<deck_id>.json

## 问卷 1230 拍板的六条（本模块直接落它）

| 题 | 答案 | 落点 |
|---|---|---|
| D1 | A 新建独立问答分区，问询台不动 | `data/qa/` 与 `spec` 分开；界面另卡 |
| D2 | A 书内 `data/qa/` + 总则 `data/preferences/` | `switch_book.ITEMS += ["qa"]` |
| D3 | B 按 B 做（AI 出题、必须带出处） | 题面由 `qa_ai` 生成；`src` 必填且要指名来源类型 |
| D4 | A 方寸六态全抄 | `pick / amend / reject（理由可选）/ askback / skip / self` |
| D5 | C + 大幅加题量（可到几百） | `MAX_QUESTIONS=80`/卷（多卷累计）；`mode` = batch / step；不再 ≤6 |
| D6 | B 一键并进，作者本人点 | `merge_deck()` 只取 pick/amend；端点 GUI 双因子 |

## 硬闸（照方寸 `qnDeckSpec.ts`，缺一即不通过、不落盘）

- 每题 ≥2 且 ≤4 个互斥选项，选项键唯一（`A/B/C…`）；
- 每个选项必须写齐 `t` 标题 / `d` 是什么+代价 / `daily` 日常后果 / `rollback` 可回滚；
- 每题必须有 `ask` 题干、`line` 验收线、`now` 现状、`notAnswer` 不答的代价、
  `src` 出处（必须指名讨论/设定/大纲/规格书/总则/批评/驳回/章，否则违约）、
  `opinion` 意见（必须点名一个选项键，且带数字或路径）；
- 题号规整成 `Q1..Qn`（唯一）；题面重复（同卷内）→ issue。

## 六态语义（与方寸 `questionnaires.ts:41-53` 对齐）

- `pick(k)`：选了某个选项；**算已答**；
- `amend(text)`：改一句（用作者原话代替选项）；**算已答**；
- `reject(k?, text?)`：否定 —— `k` 给了就是“否定这个选项”，不给就是“否定整题”；
  **理由可空**（用户 2026-12-30 原话：理由可选）；不算已答；
- `askback(text)`：把整题撕掉反问回去；`text` 必填（说清为什么问错了）；不算已答；
- `skip(text?)`：跳过（下次再问）；不算已答；
- `self(text?)`：你自判（不再问）；不算已答。
- 每次作答追加进 `<qid>.history`（带 `at`、当时的题面 `ask` 与选项标题 `option_t` 快照），
  `current` 取最后一条；`answer_count` 只算 `pick/amend` 的不同题 —— **答一题算一题**。

## 并进（D6=B）

`merge_deck(target="discuss"|"spec")`：只取 `pick/amend` 的题，写成**已定稿书级讨论**
（`discussion.open_thread("book", ...)` + `discussion.decide(...)`；每行
`Q题号 题干 → 选项/改一句`）；`target="spec"` 再调 `discuss_to_spec.merge_into_spec`
（只合并、不覆盖、冲突留 `_meta`）。**未答 / 被否 / 反问 / 跳过 / 自判一律不进**；
总则卷跨书，拒绝并进某本书的规格书。重复并进只增不删（历史行保留，现有 merge 口径）。

## 边界（本刀没做的）

- 界面（`console/src/QaPanel.vue` 另卡）；旧数据迁移（现无旧问答）；条件显隐卷；
  手写题面入口（D3 明确不要）；自动把答案写进 `setting.json`（不做，只有讨论/规格书两档合并）；
  答案修订后的"撤回并进"（不另设；重复并进按现有 merge 只增不删）。

判据：`tests/unit/test_qa.py`、`tests/http/test_qa_api.py`。
"""
from __future__ import annotations

import json
import re
import secrets
import time
from pathlib import Path

from utils.file_io import read_text, write_text

#: 作用域 → 根目录（相对工作区根）。`book` 随书归档；`general` 跨书常驻。
SCOPE_DIRS = {
    "book": Path("data") / "qa",
    "general": Path("data") / "preferences",
}
SCOPES = tuple(SCOPE_DIRS)
#: 六态（顺序即界面动作顺序）。
KINDS = ("pick", "amend", "reject", "askback", "skip", "self")
ANSWERED_KINDS = frozenset({"pick", "amend"})
MODES = ("batch", "step")
MAX_QUESTIONS = 80

_QID_RE = re.compile(r"^[A-Za-z]+\d+$")
_OPT_KEY_RE = re.compile(r"^[A-Za-z0-9]{1,3}$")
_SRC_RE = re.compile(
    r"(讨论|设定|大纲|规格书|总则|批评|驳回|第\s*\d+\s*章|章\s*\d+|data/|正文|问卷|\.json|\.md)")


class QaError(ValueError):
    """业务可读错误（域模块把它转成 400/404，不吞成 500）。"""

    def __init__(self, message, code="bad_request"):
        super().__init__(str(message))
        self.code = str(code or "bad_request")


# ---------------------------------------------------------------- 基础
def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _clean(s):
    return re.sub(r"\s+", " ", str(s if s is not None else "")).strip()


def _ask_key(s):
    """题干去重口径：去空白与常见标点，保留实词。"""
    t = re.sub(r"[\s，。！？；：、“”‘’\"'（）()《》【】\[\]—\-…!?,.;:]+", "", str(s or ""))
    return t.lower()


def check_scope(scope):
    s = str(scope or "book").strip().lower()
    if s not in SCOPE_DIRS:
        raise QaError("scope 只能是 book（本书）或 general（总则，跨书）")
    return s


def _scope_dir(root, scope):
    return Path(root) / SCOPE_DIRS[check_scope(scope)]


def decks_dir(root=".", scope="book"):
    return _scope_dir(root, scope) / "decks"


def answers_dir(root=".", scope="book"):
    return _scope_dir(root, scope) / "answers"


def check_deck_id(deck_id):
    s = str(deck_id or "").strip()
    if not re.match(r"^[A-Za-z0-9][A-Za-z0-9_-]{1,79}$", s):
        raise QaError("deck 编号不合法（只收字母/数字/下划线/连字符，2–80 位）")
    return s


def deck_path(root=".", scope="book", deck_id=""):
    return decks_dir(root, scope) / (check_deck_id(deck_id) + ".json")


def answers_path(root=".", scope="book", deck_id=""):
    return answers_dir(root, scope) / (check_deck_id(deck_id) + ".json")


def _read_json(p):
    """读 JSON；读不出返回 `(None, err)`，文件不存在返回 `(None, "")`。"""
    p = Path(p)
    if not p.is_file():
        return None, ""
    try:
        return json.loads(read_text(p)), ""
    except Exception as e:                                     # noqa: BLE001
        return None, "%s 读不出（%s: %s）" % (p.name, type(e).__name__, str(e)[:120])


def _write_json(p, data):
    write_text(Path(p), json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def _new_deck_id(root=".", scope="book"):
    base = "qa-%s-%s" % (time.strftime("%Y%m%d-%H%M%S"), secrets.token_hex(2))
    d = decks_dir(root, scope)
    cand, n = base, 1
    while (d / (cand + ".json")).exists():
        n += 1
        cand = base + "-%d" % n
    return cand


# ---------------------------------------------------------------- 校验（照方寸 qnDeckSpec）
def recommend_of(opinion):
    """从【意见】认推荐的那个选项键（与方寸 `recommendOf` 同口径）。

    只认开头字母或紧跟“选/推荐/建议/倾向”的字母 —— 意见里常出现“不比 A 差”
    这种反向提及，全文搜字母会把"提到过"当"推荐了"。
    """
    t = str(opinion or "").strip()
    if not t:
        return ""
    m = re.match(r"^([A-Za-z])[\s.、:：—-]", t)
    if m:
        return m.group(1).upper()
    m = re.search(r"(?:选|推荐|建议|倾向)\s*([A-Za-z])(?![A-Za-z])", t)
    if m:
        return m.group(1).upper()
    m = re.match(r"^([A-Za-z])$", t)
    if m:
        return m.group(1).upper()
    return ""


def _norm_option_key(raw, idx, used):
    k = str(raw or "").strip().upper()
    if not _OPT_KEY_RE.match(k) or k in used:
        # 逐字母兜底（A..Z；超过 26 个已在外层被 2–4 上限挡掉）
        n = idx
        while True:
            k = chr(65 + (n % 26)) if n < 26 else "O%d" % (n + 1)
            if k not in used and _OPT_KEY_RE.match(k):
                break
            n += 1
        return k, False
    return k, True


def validate_deck_spec(raw, scope="book", *, default_title="写作问答"):
    """校验并规整一份题面。返回 `(deck, issues)`；issues 非空 = 不通过（不落盘）。

    `raw` 是 AI 解析后的对象；`scope` 写进 deck；其余字段按 §硬闸 逐项查。
    """
    scope = check_scope(scope)
    issues = []
    if not isinstance(raw, dict):
        return None, ["顶层不是 JSON 对象"]
    if isinstance(raw.get("deck"), dict):
        raw = raw["deck"]
    title = _clean(raw.get("title")) or str(default_title or "写作问答")
    qs_raw = raw.get("questions")
    if not isinstance(qs_raw, list):
        return None, ["`questions` 缺失或不是列表"]
    if not qs_raw:
        return None, ["`questions` 是空列表（至少要出一道题）"]
    if len(qs_raw) > MAX_QUESTIONS:
        issues.append("`questions` 有 %d 道，超过单卷上限 %d（多出几卷累计到几百）"
                      % (len(qs_raw), MAX_QUESTIONS))

    out_questions = []
    used_ids, seen_asks = set(), {}

    def _unique_qid(preferred, index):
        cand = str(preferred or "").strip()
        if not (_QID_RE.match(cand) and cand.upper() not in used_ids):
            n = index + 1
            cand = "Q%d" % n
            while cand.upper() in used_ids:
                n += 1
                cand = "Q%d" % n
        used_ids.add(cand.upper())
        return cand

    for i, rq in enumerate(qs_raw):
        loc = "第 %d 题" % (i + 1)
        if not isinstance(rq, dict):
            issues.append("%s 不是对象" % loc)
            continue
        qid = _unique_qid(rq.get("id"), i)
        ask = _clean(rq.get("ask"))
        if not ask:
            issues.append("%s（%s）缺题干 ask" % (loc, qid))
        nav = _clean(rq.get("nav"))[:40]

        opts_raw = rq.get("options")
        options = []
        if not isinstance(opts_raw, list):
            issues.append("%s（%s）缺 options 列表" % (loc, qid))
            opts_raw = []
        if len(opts_raw) > 4:
            issues.append("%s（%s）有 %d 个选项，超过上限 4" % (loc, qid, len(opts_raw)))
        if len(opts_raw) < 2:
            issues.append("%s（%s）只有 %d 个选项（至少要 2 个互斥选项）"
                          % (loc, qid, len(opts_raw)))
        used_keys = set()
        for j, ro in enumerate(opts_raw[:4]):
            if not isinstance(ro, dict):
                issues.append("%s 选项[%d] 不是对象" % (loc, j))
                continue
            k, ok_key = _norm_option_key(ro.get("k"), j, used_keys)
            if not ok_key:
                issues.append("%s 选项键不合法或重复（%r）→ 已按顺序改 %s"
                              % (loc, ro.get("k"), k))
            used_keys.add(k)
            ot = _clean(ro.get("t"))
            od = _clean(ro.get("d"))
            daily = _clean(ro.get("daily"))
            rb = _clean(ro.get("rollback"))
            if not ot:
                issues.append("%s 选项 %s 没写标题 t" % (loc, k))
            if not od:
                issues.append("%s 选项 %s 没写代价 d（是什么 + 选它要付什么）" % (loc, k))
            if not daily:
                issues.append("%s 选项 %s 没写日常后果 daily（选它之后明天会看到什么）" % (loc, k))
            if not rb:
                issues.append("%s 选项 %s 没写可回滚 rollback（选错了怎么改回来）" % (loc, k))
            options.append({"k": k, "t": ot, "d": od, "daily": daily, "rollback": rb})

        line = _clean(rq.get("line"))
        now = _clean(rq.get("now"))
        not_answer = _clean(rq.get("notAnswer") if rq.get("notAnswer") is not None
                            else rq.get("not_answer"))
        opinion = _clean(rq.get("opinion"))
        src = _clean(rq.get("src"))
        look = _clean(rq.get("look"))
        if not line:
            issues.append("%s（%s）没写【验收线】—— 事后拿什么判违约" % (loc, qid))
        if not now:
            issues.append("%s（%s）没写【现状】—— 现在默认会发生什么" % (loc, qid))
        if not not_answer:
            issues.append("%s（%s）没写【不答的代价】" % (loc, qid))
        if not src:
            issues.append("%s（%s）没写【出处】—— AI 出题必须带出处（讨论/设定/大纲/规格书/总则）"
                          % (loc, qid))
        elif len(src) < 4 or not _SRC_RE.search(src):
            issues.append("%s（%s）的【出处】没指名来源类型（讨论/设定/大纲/规格书/总则/批评/驳回/章）：%s"
                          % (loc, qid, src[:40]))
        keys = {o["k"] for o in options}
        if not opinion:
            issues.append("%s（%s）没写【意见】—— 必须推荐一个选项 + 为什么（带数字或路径）"
                          % (loc, qid))
        else:
            rec = recommend_of(opinion)
            if not rec or rec not in keys:
                issues.append("%s（%s）的【意见】没点名一个存在的选项键（认不出 %s）"
                              % (loc, qid, " / ".join(sorted(keys)) or "选项"))
            if not re.search(r"\d|[A-Za-z]:[\\/]|/", opinion):
                issues.append("%s（%s）的【意见】里没有一个可核对的事实（数字或路径）"
                              % (loc, qid))

        key = _ask_key(ask)
        if key and key in seen_asks:
            issues.append("%s（%s）的题干与 %s 重复（一题只问一件事，不重复问）"
                          % (loc, qid, seen_asks[key]))
        elif key:
            seen_asks[key] = qid

        out_questions.append({
            "id": qid, "nav": nav, "ask": ask, "options": options,
            "line": line, "look": look, "src": src, "opinion": opinion,
            "now": now, "notAnswer": not_answer, "variants": [],
        })

    deck = {"version": 1, "title": title, "scope": scope, "questions": out_questions}
    if issues:
        return None, issues
    return deck, []


# ---------------------------------------------------------------- 读写 deck/answers
def load_deck(root=".", scope="book", deck_id=""):
    p = deck_path(root, scope, deck_id)
    data, err = _read_json(p)
    if err:
        raise QaError(err, "bad_deck")
    if data is None:
        raise QaError("找不到这一卷问答：%s" % check_deck_id(deck_id), "not_found")
    if not isinstance(data, dict) or not isinstance(data.get("questions"), list):
        raise QaError("这一卷问答格式不对（缺 questions 列表）：%s" % p.name, "bad_deck")
    return data


def load_answers(root=".", scope="book", deck_id=""):
    p = answers_path(root, scope, deck_id)
    data, err = _read_json(p)
    if err:
        raise QaError(err, "bad_answers")
    if data is None:
        return {"version": 1, "deck": check_deck_id(deck_id), "scope": check_scope(scope),
                "updated_at": "", "answers": {}}
    if not isinstance(data, dict):
        raise QaError("答案文件顶层不是对象：%s" % p.name, "bad_answers")
    if not isinstance(data.get("answers"), dict):
        data["answers"] = {}
    return data


def save_deck(root=".", scope="book", deck=None, *, mode="batch", source=None):
    """保存一卷题面（先校验；不合法不落盘）。返回落盘后的 deck（带 id/created_at）。"""
    scope = check_scope(scope)
    if not isinstance(deck, dict):
        raise QaError("deck 必须是对象")
    base = _clean(deck.get("title")) or "写作问答"
    mode = str(mode or deck.get("mode") or "batch").strip().lower()
    if mode not in MODES:
        raise QaError("mode 只能是 batch（按卷批量）或 step（逐题）")
    # 重新过校验，防绕过 validate_deck_spec 直接写脏数据
    clean, issues = validate_deck_spec(deck, scope, default_title=base)
    if issues:
        raise QaError("题面不合规，未落盘：" + "；".join(issues[:5]), "invalid_deck")
    clean["mode"] = mode
    deck_id = _new_deck_id(root, scope)
    clean["id"] = deck_id
    clean["created_at"] = _now()
    clean["updated_at"] = clean["created_at"]
    clean["source"] = dict(source or {})
    _write_json(deck_path(root, scope, deck_id), clean)
    ap = answers_path(root, scope, deck_id)
    if not ap.exists():
        _write_json(ap, {"version": 1, "deck": deck_id, "scope": scope,
                         "title": clean["title"], "created_at": clean["created_at"],
                         "updated_at": clean["created_at"], "answers": {}})
    return clean


def write_deck_obj(root=".", scope="book", deck=None):
    """写回已存在的 deck（改版/加 variants 时用；不动 created_at）。"""
    scope = check_scope(scope)
    did = check_deck_id(deck.get("id"))
    deck["updated_at"] = _now()
    deck["scope"] = scope
    _write_json(deck_path(root, scope, did), deck)
    return deck


def _counts(deck, ans):
    """统计当前状态（键 = 六态 + open）。"""
    counts = {k: 0 for k in KINDS}
    counts["open"] = 0
    amap = (ans or {}).get("answers") or {}
    for q in (deck or {}).get("questions") or []:
        qid = str(q.get("id"))
        cur = (amap.get(qid) or {}).get("current") if isinstance(amap.get(qid), dict) else None
        kind = str((cur or {}).get("kind") or "open")
        if kind not in counts:
            kind = "open"
        counts[kind] += 1
    return counts


def list_decks(root=".", scope="book"):
    """列出一卷卷问答（新到旧）。读不出的卷也列出并带 `ok:false`（不假装不存在）。"""
    scope = check_scope(scope)
    d = decks_dir(root, scope)
    out = []
    if not d.is_dir():
        return out
    for p in sorted(d.glob("*.json")):
        did = p.stem
        try:
            deck = load_deck(root, scope, did)
            ans = load_answers(root, scope, did)
            counts = _counts(deck, ans)
            qs = deck.get("questions") or []
            out.append({
                "ok": True, "id": did, "title": deck.get("title") or did,
                "scope": scope, "mode": deck.get("mode") or "batch",
                "created_at": deck.get("created_at") or "",
                "updated_at": deck.get("updated_at") or ans.get("updated_at") or "",
                "total": len(qs),
                "answered": counts["pick"] + counts["amend"],
                "counts": counts,
            })
        except Exception as e:                                 # noqa: BLE001
            out.append({"ok": False, "id": did, "title": did, "scope": scope,
                        "error": str(e)[:160]})
    out.sort(key=lambda x: str(x.get("created_at") or ""), reverse=True)
    return out


def _build_summary(questions):
    locked, askback, rejected, skipped, self_items, open_q = [], [], [], [], [], []
    for q in questions or []:
        state = q.get("state") or "open"
        ans = q.get("answer") or {}
        row = {"qid": q.get("id"), "nav": q.get("nav") or "", "ask": q.get("ask") or "",
               "line": q.get("line") or "", "answer": ans, "history": q.get("history") or []}
        if state in ANSWERED_KINDS:
            locked.append(row)
        elif state == "askback":
            askback.append(row)
        elif state == "reject":
            rejected.append(row)
        elif state == "skip":
            skipped.append(row)
        elif state == "self":
            self_items.append(row)
        else:
            open_q.append({"qid": q.get("id"), "nav": q.get("nav") or "",
                           "ask": q.get("ask") or ""})
    return {"locked": locked, "askback": askback, "open": open_q,
            "rejected": rejected, "skipped": skipped, "self": self_items}


def read_deck(root=".", scope="book", deck_id=""):
    """读一卷：题面 + 每题当前答案/历史 + summary/计数。"""
    scope = check_scope(scope)
    did = check_deck_id(deck_id)
    deck = load_deck(root, scope, did)
    ans = load_answers(root, scope, did)
    amap = ans.get("answers") or {}
    questions = []
    for q in deck.get("questions") or []:
        qq = dict(q)
        qid = str(q.get("id"))
        rec = amap.get(qid) if isinstance(amap.get(qid), dict) else {}
        cur = rec.get("current") or None
        qq["answer"] = cur
        qq["history"] = list(rec.get("history") or [])
        qq["state"] = str((cur or {}).get("kind") or "open")
        questions.append(qq)
    full = dict(deck)
    full["questions"] = questions
    counts = _counts(deck, ans)
    summary = _build_summary(questions)
    return {"deck": full, "answers": amap, "counts": counts,
            "answered": counts["pick"] + counts["amend"],
            "total": len(questions), "summary": summary}


# ---------------------------------------------------------------- 作答（六态，append-only）
def _find_question(deck, qid):
    for i, q in enumerate(deck.get("questions") or []):
        if str(q.get("id")) == str(qid):
            return i, q
    raise QaError("这一卷里没有题 %s" % qid, "no_question")


def _option_of(q, k):
    for o in q.get("options") or []:
        if str(o.get("k")).upper() == str(k).upper():
            return o
    return None


def answer(root=".", scope="book", deck_id="", qid="", kind="", k="", text="", reason=""):
    """记一次作答（六态）；返回 `{event, current, history, counts, answered}`。

    - `pick`：k 必填且必须是当前选项键；
    - `amend`：text 必填；
    - `reject`：k 可选（否定某选项）/ 不传=否定整题；**reason 可空**（理由可选）；
    - `askback`：text 必填（为什么这题问错了）；
    - `skip` / `self`：text 可选。
    每次作答都追加进 history（带时间与题面/选项快照），不覆盖历史。
    """
    scope = check_scope(scope)
    did = check_deck_id(deck_id)
    kind = str(kind or "").strip().lower()
    if kind not in KINDS:
        raise QaError("作答动作只能是 %s" % " / ".join(KINDS))
    deck = load_deck(root, scope, did)
    ans = load_answers(root, scope, did)
    _i, q = _find_question(deck, qid)
    qid = str(q.get("id"))
    k_raw = str(k or "").strip().upper()
    text = str(text or "").strip()
    reason = str(reason or "").strip()

    event = {"kind": kind, "k": "", "option_t": "", "text": "", "reason": "",
             "ask": q.get("ask") or "", "nav": q.get("nav") or "", "at": _now()}
    if kind == "pick":
        if not k_raw:
            raise QaError("pick 需要 k（选了哪个选项）")
        opt = _option_of(q, k_raw)
        if opt is None:
            raise QaError("这一题的选项里没有 %s（现有：%s）"
                          % (k_raw, " / ".join(str(o.get("k")) for o in (q.get("options") or []))))
        event["k"] = str(opt.get("k")).upper()
        event["option_t"] = str(opt.get("t") or "")
    elif kind == "amend":
        if not text:
            raise QaError("amend（改一句）需要写你要的说法")
        event["text"] = text
    elif kind == "reject":
        if k_raw:
            opt = _option_of(q, k_raw)
            if opt is None:
                raise QaError("否定选项时 k 必须是现有选项键（现有：%s）"
                              % " / ".join(str(o.get("k")) for o in (q.get("options") or [])))
            event["k"] = str(opt.get("k")).upper()
            event["option_t"] = str(opt.get("t") or "")
        # reason 可空（用户 2026-12-30：理由可选）
        event["reason"] = reason
        event["text"] = text or reason
    elif kind == "askback":
        if not text:
            raise QaError("撕题反问要写一句：这题为什么问错了（会交回给 AI 重出）")
        event["text"] = text
        event["reason"] = reason
    else:  # skip / self
        event["text"] = text
        event["reason"] = reason

    amap = ans.setdefault("answers", {})
    rec = amap.get(qid)
    if not isinstance(rec, dict):
        rec = {"current": None, "history": []}
    history = rec.get("history")
    if not isinstance(history, list):
        history = []
    history.append(event)
    rec["history"] = history
    rec["current"] = event
    amap[qid] = rec
    ans["updated_at"] = event["at"]
    ans.setdefault("deck", did)
    ans.setdefault("scope", scope)
    _write_json(answers_path(root, scope, did), ans)

    counts = _counts(deck, ans)
    return {"ok": True, "scope": scope, "deck": did, "qid": qid,
            "event": event, "current": event, "history": history,
            "counts": counts, "answered": counts["pick"] + counts["amend"],
            "total": len(deck.get("questions") or [])}


def answer_count(root=".", scope="book", deck_id=""):
    """已答数（只算 pick/amend 的不同题 —— 答一题算一题）。"""
    r = read_deck(root, scope, deck_id)
    return int(r["answered"])


# ---------------------------------------------------------------- 并进（D6=B：只取已锁定，作者本人点）
def merge_topic(deck):
    """这一卷并进书级讨论时的主题名（带 id 尾四位防重名；可读）。"""
    did = str(deck.get("id") or "")
    tail = did.rsplit("-", 1)[-1] if did else ""
    title = _clean(deck.get("title")) or "问答"
    return "问答：" + title + (("（" + tail + "）") if tail else "")


def locked_lines(deck, answers=None):
    """把 `pick/amend` 的答案收成约束行；其余状态一律不进。"""
    out = []
    amap = (answers or {}).get("answers") or {}
    for q in deck.get("questions") or []:
        qid = str(q.get("id"))
        rec = amap.get(qid) if isinstance(amap.get(qid), dict) else {}
        cur = rec.get("current") if isinstance(rec, dict) else None
        if not isinstance(cur, dict):
            continue
        kind = cur.get("kind")
        if kind not in ANSWERED_KINDS:
            continue
        ask = str(cur.get("ask") or q.get("ask") or "").strip()
        if kind == "pick":
            who = "%s. %s" % (cur.get("k") or "", cur.get("option_t") or "")
            val = who.strip()
        else:
            val = str(cur.get("text") or "").strip()
        if not val:
            continue
        out.append("%s %s → %s" % (qid, ask, val))
    return out


def merge_deck(root=".", scope="book", deck_id="", target="discuss"):
    """把已锁定答案并进书级讨论定稿（`target=discuss`）或再并进规格书（`target=spec`）。

    - 只取 `pick/amend`；未答 / 被否 / 反问 / 跳过 / 自判**不进**；
    - 总则（general）跨书，不能并进某本书的规格书 → QaError；
    - 讨论落盘复用 `discussion.open_thread("book", ...)` + `discussion.decide(...)`；
    - `spec` 复用 `discuss_to_spec.merge_into_spec`（只合并、不覆盖、冲突留 `_meta`）。
    """
    scope = check_scope(scope)
    if scope != "book":
        raise QaError("总则卷（general）跨书，不能并进某一本书的书级讨论或规格书")
    target = str(target or "discuss").strip().lower()
    if target not in ("discuss", "spec"):
        raise QaError("target 只能是 discuss（并进书级讨论定稿）或 spec（并进规格书）")
    did = check_deck_id(deck_id)
    deck = load_deck(root, scope, did)
    ans = load_answers(root, scope, did)
    lines = locked_lines(deck, ans)
    if not lines:
        raise QaError("这一卷还没有已答（点选/改一句）的题 —— 未答/被否/反问/跳过/自判不进下游")
    topic = merge_topic(deck)
    from utils import discussion
    discussion.open_thread(discussion.BOOK_SCOPE, topic,
                           question="由写作讨论问答卷《%s》（%s）并进；只收已答（点选/改一句）的题。"
                                    % (deck.get("title") or did, did),
                           root=str(root))
    ok, msg = discussion.decide(discussion.BOOK_SCOPE, topic, must=lines,
                                summary="", root=str(root), by="author")
    if not ok:
        raise QaError("并进书级讨论定稿失败：" + str(msg), "merge_failed")
    result = {"ok": True, "deck": did, "topic": topic, "target": target,
              "locked": len(lines), "lines": lines,
              "message": "已并进书级讨论定稿《%s》（%d 条已答题）" % (topic, len(lines))}
    if target == "spec":
        from utils import discuss_to_spec
        ok2, msg2, stats = discuss_to_spec.merge_into_spec(root=str(root))
        if not ok2:
            raise QaError("书级讨论已定稿，但并进规格书失败：" + str(msg2), "merge_spec_failed")
        result["message"] += "；已并进规格书：%s" % msg2
        result["spec"] = {"message": msg2, "stats": stats}
    return result


def summary_text(result):
    """一行摘要（日志 / 接口回执用；不把未答当通过）。"""
    r = read_deck(result).get("summary") if isinstance(result, dict) and "deck" in result else {}
    return "已锁定 %d · 未决 %d · 已否 %d · 跳过 %d · 自判 %d" % (
        len(r.get("locked") or []),
        len(r.get("askback") or []) + len(r.get("open") or []),
        len(r.get("rejected") or []), len(r.get("skipped") or []),
        len(r.get("self") or []))
