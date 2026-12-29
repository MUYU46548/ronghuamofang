# -*- coding: utf-8 -*-
"""讨论语境（方案 D）：把“给它看什么”从“怎么跑多轮”里拆出来。

## 为什么要拆（作者 2026-12-02 拍板）

原来 `discuss_ai.build_messages(chapter, ...)` 把两件事写死在一起：

    ① 上下文从哪来  —— 本章大纲 + 本章正文 + 章级已拍板约束
    ② 怎么跑多轮    —— system 前缀 / 历史 / 本轮指令

而作者要的“**写作讨论**”发生在**开写之前**：没有章、没有正文，常常连素材都没有，
讨论的是"写什么"。若硬用 `chapter=0` 蹭现有骨架，① 会全部落空，
还得在十几个函数里长 `if chapter == 0: 跳过…` 的特判 —— 那正是本项目反复踩的
"做了一半"。

所以这里把 ① 抽成**可插拔的语境**，② 一个字不改：

    语境 · 章级（ChapterContext，现状）  大纲 + 正文 + 章约束；证据必须 quote 命中原文
    语境 · 写作（BookContext，新增）     已答内容 + 设定(可空) + 大纲(可空) + 旧结论
                                          证据**不许** quote（没有原文可引）
    语境 · 成稿期（BookDraftContext）     全书已成稿（config 的章数全有正文）时自动用：
                                          载入成稿正文（可跨章 quote）+ 裁判源顺序 + 驳回账

## 两条硬规矩

1. **章级语境的行为一个字不许变**。它是既有 374 条 e2e 与全部章级讨论判据的基线，
   所以 `ChapterContext.background()` 是把原 `build_messages` 里那一段**原样搬过来**，
   没有顺手"改进"。
2. **写作语境不许编造事实根据**。没有的东西就写"没有"，并明确告诉模型
   "不要引用原文"。给空背景还让它硬引，等于逼它编。

## 关于“事实常识 + 写作技法”（作者提到的，现阶段不做）

作者 2026-12-02 补了一句：事实根据除了大纲/素材，还该有**各类事实常识与写作技法**
（防止写出低级错误），但承认"非常重的工程，现阶段可以不做"。

本模块给它留了**一句话的接口**（`BookContext.facts_hint`），现在固定返回空串，
不占提示词、不假装有。真要做时的落点是：`data/kb/facts/` + `data/kb/craft/`，
按讨论主题检索后拼进背景段 —— 那是独立一轮的活，不在本次范围。
"""
from __future__ import annotations

from pathlib import Path

from utils import discussion
from utils.file_io import read_text

#: 成稿期书级讨论最多载入多少正文字符 / 单章截断上限（大书超限时明说“没载入的引用不到”）
BOOK_DRAFT_TOTAL_CHARS = 60000
BOOK_DRAFT_CHAPTER_CHARS = 15000


def _chapter_numbers(root="."):
    """盘上出现过的章号（refined / checked / raw 任一层的数字文件）。"""
    nums = set()
    root = Path(root)
    for layer in ("refined", "checked", "raw"):
        d = root / "data" / "chapters" / layer
        if not d.is_dir():
            continue
        for p in d.glob("*.md"):
            if p.stem.isdigit():
                nums.add(int(p.stem))
    return sorted(nums)


def _project_chapter_total(root="."):
    """配置里的全书章数；读不到 / 非正数返回 0。"""
    p = Path(root) / "config" / "project.yaml"
    if not p.is_file():
        return 0
    try:
        from utils.project_config import load_project_yaml
        proj = load_project_yaml(p) or {}
        total = int(((proj.get("book") or {}).get("chapters") or 0))
        return total if total > 0 else 0
    except Exception:                                          # noqa: BLE001
        return 0


def book_draft_ready(root="."):
    """是不是“全书已成稿”：配置的 1..N 章每一章都在盘上有正文。

    只有明确成立才切第三语境；没配置章数 / 只写了几章 → 不切，
    仍走原来的 BookContext（写前、禁止 quote）——旧行为不被顺手改掉。
    """
    total = _project_chapter_total(root)
    if total <= 0:
        return False
    have = set(_chapter_numbers(root))
    return all(n in have for n in range(1, total + 1))


def draft_chapters(root="."):
    """成稿期要载入的各章正文：[{chapter, layer, text}]（越高层优先）。"""
    from utils.discuss_ai import chapter_body
    out = []
    for n in _chapter_numbers(root):
        body, layer = chapter_body(n, root)
        if str(body or "").strip():
            out.append({"chapter": n, "layer": layer, "text": body})
    return out


def _ledger_and_canon_block(root="."):
    """四账合并（含驳回账/批评账 + 已定决策去重）——进讨论背景，别让 AI 重提被否的。"""
    try:
        from utils.ledger_merge import build_block, current_book_name
        canon_text = ""
        try:
            from utils import canon as _canon
            cp = Path(root) / _canon.PATH
            canon_text = _canon.read(str(cp)) if cp.is_file() else ""
        except Exception:                                      # noqa: BLE001
            canon_text = ""
        return build_block(root=root, chapter=None, book=current_book_name(root),
                           canon_text=canon_text, max_chars=1800) or ""
    except Exception:                                          # noqa: BLE001
        return ""

class ContextBase:
    """讨论语境。两个方法：`background()` 出背景段，`evidence_rule()` 出证据规矩。"""

    scope = "generic"

    def background(self, topic, root=".", cfg=None):
        raise NotImplementedError

    def evidence_rule(self):
        """证据校验口径（写进背景，也供 verify 阶段判断）。"""
        raise NotImplementedError

    def verify_payload(self, payload, root="."):
        """校验一轮输出里的证据。返回 (payload, report)。"""
        raise NotImplementedError


# ---------------------------------------------------------------- 章级（现状）
class ChapterContext(ContextBase):
    """章级讨论的语境 —— **与拆分前的行为逐字一致**。

    原实现见 git 历史 `discuss_ai.build_messages`（2026-12-02 之前）。
    搬过来时只把 `chapter` 的取法换成 `int(chapter)`，其余不动。
    """

    scope = "chapter"

    def __init__(self, chapter):
        self.chapter = int(chapter)

    def background(self, topic, root=".", cfg=None):
        from utils.discuss_ai import BODY_CAP, chapter_body, chapter_outline

        chapter = self.chapter
        bg = ["**当前讨论**：第 %d 章 · %s" % (chapter, topic or "未命名")]
        md, js = discussion.thread_paths(chapter, topic, root)
        state = discussion._read_json(js)                     # noqa: SLF001
        if state.get("summary"):
            bg.append("**已有结论**：%s" % state.get("summary"))
        sess = discussion.load_session(chapter, topic, root)
        if str(sess.get("summary") or "").strip():
            bg.append("**更早轮次的摘要**：\n%s" % str(sess.get("summary")).strip())
        cons = discussion.render_for_prompt(chapter, root)
        if cons:
            bg.append(cons.replace("## 本章讨论结论（作者已拍板，必须落实）",
                                   "**这一章已经拍板的约束**"))

        outline = chapter_outline(chapter, root)
        if outline.strip():
            bg.append("**本章大纲**：\n" + outline.strip()[:3000])

        body, layer = chapter_body(chapter, root)
        if body.strip():
            cut = body.strip()
            note = ""
            if len(cut) > BODY_CAP:
                cut = cut[:BODY_CAP]
                note = ("\n（正文过长，只给了前 %d 字；后面的内容你引用不到就不要引）"
                        % BODY_CAP)
            bg.append("**本章正文（%s 层，引用必须逐字来自这里）**：\n"
                      "<<<本章正文开始>>>\n%s\n<<<本章正文结束>>>%s" % (layer, cut, note))
        else:
            bg.append("**本章还没有正文**。这一轮只能谈大纲与设定："
                      "不要写 `kind: quote` 的证据（没有原文可引），用 outline/setting/judge。")
        return "\n\n".join(bg)

    def evidence_rule(self):
        return "quote 必须逐字命中本章正文"

    def verify_payload(self, payload, root="."):
        from utils.discuss_ai import verify_evidence
        return verify_evidence(payload, self.chapter, root)


# ---------------------------------------------------------------- 书级（新增）
class BookContext(ContextBase):
    """写作讨论的语境：开写之前，谈"写什么"。

    ## 与章级的三点不同

    | | 章级 | 写作讨论（本节） |
    |---|---|---|
    | 读什么 | 本章大纲 + 本章正文 + 章约束 | **已答内容 + 设定 + 大纲 + 旧结论**（后三样常为空） |
    | 证据 | `quote` 必须命中原文 | **禁止 quote**（没有原文可引） |
    | 产物 | 章级动作（改这一段/整章重写） | 素材 / 设定 / 大纲草案 |

    ## 为什么不许 quote

    开写前没有正文。若允许 `quote`，模型要么编一段"原文"（然后校验失败、整轮作废），
    要么被逼着把设定当成"原文"引用 —— 两种都会污染后续。所以这里直接把规矩说死，
    并让 `verify_payload` 把出现的 quote **降级成 setting 类**而不是拒绝整轮
    （讨论本来就该宽松，卡死会让人没法聊）。
    """

    scope = "book"

    def __init__(self, spec=None, root="."):
        self.root = Path(root)
        self.spec = spec

    # ---- 事实根据（现阶段留空接口，见模块 docstring 末尾）----
    @property
    def facts_hint(self):
        """事实常识 / 写作技法的检索结果。**现在恒为空串**，不占提示词。

        作者提过这是"保下限"的重工程，现阶段不做。留这个属性是为了让将来接进来
        时只改这一处，不用重新翻装配逻辑。
        """
        return ""

    def _read_spec(self):
        if self.spec is not None:
            return self.spec
        try:
            from utils import briefing
            return briefing.load_spec(self.root)
        except Exception:                                      # noqa: BLE001
            return None

    def _scope_title(self, topic):
        return "**当前讨论**：整本书 · %s（开写之前的写作讨论）" % (topic or "未命名")

    def _draft_block(self, root="."):
        return ""

    def _evidence_rule_block(self):
        return ("**证据规矩**：这次讨论**没有正文可引**，所以"
                "**不要输出 `kind: quote` 的证据**（那会是一条假引文）。"
                "要举依据就用 `setting`（设定集里的）、`outline`（大纲里的），"
                "或者干脆不用证据、直接说你的判断与理由。")

    def _no_answers_block(self):
        return ("**作者还没有答过问卷。**这一轮请先问清他要写什么，"
                "不要假设题材、视角、基调 —— 也不要替他定。")

    def _no_setting_block(self):
        return ("**这本书还没有设定集。**这一轮的产出应该朝着"
                "“先把人、地、事说清楚”走。")

    def _no_outline_block(self):
        return "**还没有整体大纲。**"

    def background(self, topic, root=".", cfg=None):
        bg = [self._scope_title(topic)]

        spec = self._read_spec()
        spec = spec if isinstance(spec, dict) else {}

        # ---- 已答内容（规格书）----
        answers = (spec.get("_meta") or {}).get("spec", {}).get("answers") \
            if isinstance(spec.get("_meta"), dict) else None
        # 兼容原始 spec 形态（answers 直接在顶层，值是 pick/custom/veto）
        if not answers:
            from utils import briefing as _bf
            qmap = {q["id"]: q for q in getattr(_bf, "QUESTIONS", ())}
            raw = spec.get("answers") or {}
            answers = {}
            for qid, a in raw.items():
                if qid in qmap and isinstance(a, dict):
                    try:
                        answers[qid] = _bf._answer_text(qid, a, qmap)   # noqa: SLF001
                    except Exception:                          # noqa: BLE001
                        continue
        if answers:
            lines = ["**作者已经定下的（答题结论）**："]
            for qid, text in answers.items():
                lines.append("- %s：%s" % (qid, text))
            bg.append("\n".join(lines))
        else:
            bg.append(self._no_answers_block())

        plan = spec.get("plan") or {}
        if plan.get("title"):
            bg.append("**方案底子**：%s%s" % (
                plan.get("title"),
                ("（" + "、".join(plan.get("tags") or []) + "）") if plan.get("tags") else ""))

        brain = str(spec.get("brain") or "").strip()
        if brain:
            bg.append("**作者的原话（未整理，最高优先级）**：\n%s" % brain[:2000])

        # ---- 设定集（可能为空：开写前常常没有）----
        setting_path = self.root / "data" / "setting" / "setting.json"
        if setting_path.is_file():
            try:
                from utils import setting_brief
                brief = setting_brief.build(str(setting_path))
                if brief.get("block"):
                    bg.append("**已有设定集摘要**：\n" + brief["block"])
            except Exception:                                  # noqa: BLE001
                pass
        else:
            bg.append(self._no_setting_block())

        # ---- 大纲（可能为空）----
        outline = self.root / "data" / "outline" / "global.md"
        if outline.is_file():
            try:
                txt = read_text(outline).strip()
            except Exception:                                  # noqa: BLE001
                txt = ""
            if txt:
                bg.append("**已有整体大纲**（前 3000 字）：\n" + txt[:3000])
        else:
            bg.append(self._no_outline_block())

        # ---- 以前的写作讨论结论 ----
        try:
            cons = discussion.load_constraints(discussion.BOOK_SCOPE, str(self.root))
            if any(cons.values()):
                lines = ["**之前几轮写作讨论已经拍板的**："]
                for key, label in discussion.DIMENSIONS:
                    for item in (cons.get(key) or [])[:6]:
                        lines.append("- [%s] %s" % (label, item))
                bg.append("\n".join(lines))
        except Exception:                                      # noqa: BLE001
            pass

        # ---- 事实常识 / 技法（现阶段恒空）----
        fh = self.facts_hint
        if fh:
            bg.append("**事实与技法参考**：\n" + fh)

        draft = self._draft_block(root)
        if draft:
            bg.append(draft)

        ledger = _ledger_and_canon_block(root)
        if ledger:
            bg.append(ledger)

        # ---- 证据规矩 ----
        bg.append(self._evidence_rule_block())
        return "\n\n".join(bg)

    def evidence_rule(self):
        return "禁止 quote（没有原文可引）；只认 setting / outline / 无证据"

    def verify_payload(self, payload, root="."):
        """把 quote 降级成 setting，**不拒绝整轮**。

        为什么不拒绝：讨论是开放式的，卡死会让人没法聊；而"引文没命中"在这里
        本来就不该判错（压根没有原文）。降级 + 在 report 里写明，比整轮作废有用。
        """
        items = []
        downgraded = 0
        for ev in payload.get("evidence") or []:
            ev = dict(ev or {})
            if ev.get("kind") == "quote":
                ev["kind"] = "setting"
                ev["downgraded_from"] = "quote"
                ev["verified"] = None
                downgraded += 1
            else:
                ev["verified"] = None
            items.append(ev)
        out = dict(payload)
        out["evidence"] = items
        return out, {"scope": "book", "downgraded_quotes": downgraded,
                     "verified": 0, "total": len(items)}


# ---------------------------------------------------------------- 书级 · 成稿期（第三态）
class BookDraftContext(BookContext):
    """成稿期书级讨论：全书已有正文，讨论可以跨章、跨正典引原文。

    和写前 BookContext 的区别只有三件（就是 12-09 评估写的缺口）：
    1. 正文：载入各章成稿正文（总/单章字符上限；没载入的明说“引用不到”）；
       证据可以跨章 quote，并按跨章核验（`verify_evidence_book`）；
    2. 裁判源：背景写明“只在实际存在的来源中比较：已发表正文 > 设定词条 >
       年表 > 本书旧稿；缺项写无此来源，新事实标待作者定”，每条证据自动带
       `authority {rank,label}`；
    3. 驳回账：背景并入 `ledger_merge.build_block`（已否/绝不发生含理由；
       含批评账与驳回账），被否过的建议再提时 AI 先看到旧理由。

    触发条件由 `for_chapter` 判定：**只有全书已成稿**才切这一类；
    没写满/没配置章数的书仍走写前 BookContext，旧行为一个字节不改。
    """

    scope = "book_draft"

    def _scope_title(self, topic):
        return ("**当前讨论**：整本书 · %s（成稿期：全书已有正文，可跨章引原文）"
                % (topic or "未命名"))

    def _draft_block(self, root="."):
        chapters = draft_chapters(root)
        if not chapters:
            return ""
        lines = ["**成稿期正文（引用必须逐字来自下面章节；没载入的章节引用不到就不要引）**"]
        used = 0
        omitted = []
        cut_notes = []
        for ch in chapters:
            n = int(ch["chapter"])
            text = str(ch["text"] or "").strip()
            if used >= BOOK_DRAFT_TOTAL_CHARS:
                omitted.append(n)
                continue
            room = BOOK_DRAFT_TOTAL_CHARS - used
            cut = text
            if len(cut) > BOOK_DRAFT_CHAPTER_CHARS:
                cut = cut[:BOOK_DRAFT_CHAPTER_CHARS]
                cut_notes.append("第 %d 章只给了前 %d 字" % (n, BOOK_DRAFT_CHAPTER_CHARS))
            if len(cut) > room:
                cut = cut[:room]
                cut_notes.append("第 %d 章在总上限处截断" % n)
            used += len(cut)
            lines.append("### 第 %d 章（%s 层）\n<<<第 %d 章正文开始>>>\n%s\n<<<第 %d 章正文结束>>>"
                         % (n, ch.get("layer") or "?", n, cut, n))
        if cut_notes:
            lines.append("（注意：%s；后面的内容引用不到。）" % "；".join(cut_notes[:6]))
        if omitted:
            lines.append("（因总字数上限未载入：第 %s 章；这些章引用不到。）"
                         % "、".join(str(x) for x in omitted[:20]))
        return "\n\n".join(lines)

    def _no_answers_block(self):
        return ("**还没有问卷答题记录（可选）**：不影响对已载入成稿正文的讨论；"
                "未定的事实/口径标“待作者定”，不要自己定。")

    def _no_setting_block(self):
        return "**这本书还没有设定集**：引用 setting 时以已载入正文为准，不要编造设定。"

    def _no_outline_block(self):
        return "**还没有整体大纲**：结论以已载入成稿正文与作者拍板为准。"

    def _evidence_rule_block(self):
        return (
            "**证据规矩**：这是成稿期书级讨论。`quote` 必须**逐字**出现在上面"
            "已载入的任一章节正文里（可以跨章）；每个改法/建议至少附一条 `quote`。"
            "裁判源只在实际存在的来源中比较：**已发表正文 > 设定词条 > 年表 > 本书旧稿**；"
            "缺的来源写“无此来源”，新事实没有依据就标“待作者定”，不要自己定。"
            "已被否掉的建议不要重提；要重提先说明为什么和上次不同。"
        )

    def evidence_rule(self):
        return "quote 必须逐字命中已载入的任一章节正文（可跨章）；可引 setting/outline 作补充"

    def verify_payload(self, payload, root="."):
        from utils.discuss_ai import verify_evidence_book
        return verify_evidence_book(payload, root)


# ---------------------------------------------------------------- 工厂
def for_chapter(chapter, root="."):
    """按 `chapter` 取对应语境：

    - 章级 → `ChapterContext`
    - 书级且**全书已成稿** → `BookDraftContext`（第三态：可跨章引原文）
    - 书级未成稿 → `BookContext`（写前：禁止 quote）
    """
    if discussion.is_book_scope(chapter):
        if book_draft_ready(root):
            return BookDraftContext(root=root)
        return BookContext(root=root)
    return ChapterContext(chapter)


def background_for(chapter, topic, root=".", cfg=None):
    """便捷入口：不管哪种语境，都返回背景段（供 `build_messages` 调用）。"""
    return for_chapter(chapter, root).background(topic, root=root, cfg=cfg)
