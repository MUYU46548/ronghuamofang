# -*- coding: utf-8 -*-
"""成稿期书级讨论（P0 第一刀，2026-12-29）。

锁住 12-09 缺口评估写的那三件：
1. 第三语境：只有**全书已成稿**（config 的章数全有正文）才切 `BookDraftContext`；
   未成稿仍是 `BookContext`（禁止 quote），旧行为不变；
2. 跨章引文：quote 可命中任一章节，带 `anchor {chapter, para_index, para_hash}`，
   每条证据带 `authority {source, rank, label}`（裁判源：正文 > 设定 > 年表 > 旧稿）；
3. 驳回账：`ledger_merge.build_block` 的已否理由进讨论背景；改法/动作必须带 quote 证据。

用法：python tests/unit/test_discuss_book_draft.py
"""
import io
import json
import shutil
import sys
import tempfile
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from utils import (discuss_ai, discuss_context, discussion,           # noqa: E402
                   dislike_ledger, evidence_verify_report as ev_rpt)

PASS, FAIL = [], []

BODY1 = "## 第1章 起\n\n第一章的句子：他在码头等到天亮，船始终没来。\n"
BODY2 = "## 第2章 承\n\n第二章的句子：她把信放进抽屉，锁上了。\n"
QUOTE2 = "她把信放进抽屉，锁上了。"


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  -> " + str(detail)[:220]) if detail else ""))


def make_root(total=2, chapters=None, config=True):
    tmp = Path(tempfile.mkdtemp(prefix="nf_book_draft_"))
    if config:
        (tmp / "config").mkdir()
        (tmp / "config" / "project.yaml").write_text(
            "book:\n  name: 测试书\n  chapters: %d\n" % total, encoding="utf-8")
    raw = tmp / "data" / "chapters" / "raw"
    raw.mkdir(parents=True)
    for n, text in (chapters or [(1, BODY1), (2, BODY2)]):
        (raw / ("%02d.md" % n)).write_text(text, encoding="utf-8")
    return tmp


def case_context_selection():
    print("\n[1] 第三语境只在全书已成稿时切")
    # 没配置章数：一个章正文也不算成稿
    t1 = make_root(total=2, chapters=[(1, BODY1)], config=False)
    try:
        c = discuss_context.for_chapter("book", t1)
        check("无配置 → 仍是 BookContext", isinstance(c, discuss_context.BookContext)
              and not isinstance(c, discuss_context.BookDraftContext), type(c).__name__)
        check("scope 仍是 book（写前）", c.scope == "book")
    finally:
        shutil.rmtree(t1, ignore_errors=True)
    # 配置 2 章但只写了一章：仍写前
    t2 = make_root(total=2, chapters=[(1, BODY1)])
    try:
        c = discuss_context.for_chapter("book", t2)
        check("只写了一章 → 仍 BookContext",
              not isinstance(c, discuss_context.BookDraftContext), type(c).__name__)
        check("章级仍是 ChapterContext",
              discuss_context.for_chapter(3, t2).scope == "chapter")
    finally:
        shutil.rmtree(t2, ignore_errors=True)
    # 配置 2 章且两章都有正文：成稿期
    t3 = make_root(total=2, chapters=[(1, BODY1), (2, BODY2)])
    try:
        c = discuss_context.for_chapter("book", t3)
        check("两章齐 → BookDraftContext",
              isinstance(c, discuss_context.BookDraftContext), type(c).__name__)
        check("scope=book_draft", c.scope == "book_draft",
              getattr(c, "scope", None))
        check("0 / None 也按书级成稿期", discuss_context.for_chapter(0, t3).scope == "book_draft")
    finally:
        shutil.rmtree(t3, ignore_errors=True)


def case_background_and_rejection():
    print("\n[2] 背景：跨章正文 + 裁判源 + 驳回账")
    tmp = make_root(total=2)
    try:
        dislike_ledger.record(root=str(tmp), kind="text", claim="把踩镲当作AI味",
                              reason="这是作者亲笔")
        ctx = discuss_context.for_chapter("book", tmp)
        bg = ctx.background("结尾", root=tmp)
        check("背景标成稿期且可跨章", "成稿期" in bg and "可跨章" in bg, bg[:200])
        check("两章正文都载入", "第一章的句子" in bg and "第二章的句子" in bg)
        check("裁判源顺序写清", all(x in bg for x in
              ("已发表正文", "设定词条", "年表", "本书旧稿")), bg[:2000])
        check("缺来源/待作者定写清", "无此来源" in bg and "待作者定" in bg)
        check("驳回账带理由进入背景", "踩镲" in bg and "作者亲笔" in bg)
        check("成稿期不再写“不要输出 quote”",
              "不要输出 `kind: quote`" not in bg)
        check("成稿期不再用写前口吻（“开写之前/请先问清他要写什么”）",
              "开写之前" not in bg and "请先问清他要写什么" not in bg)
        check("evidence_rule 说清可跨章", "任一章节" in ctx.evidence_rule())
        m, meta = discuss_ai.build_messages("book", "结尾", "", root=tmp)
        check("build_messages meta scope/body 正确",
              meta.get("scope") == "book_draft" and meta.get("body_chars", 0) > 0, meta)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def case_cross_chapter_verify():
    print("\n[3] 跨章 quote 核验：锚点 + 裁判源 + 无 quote 拒")
    tmp = make_root(total=2)
    try:
        ctx = discuss_context.for_chapter("book", tmp)
        payload = {"text": "第二章把信锁进抽屉，这决定结尾。", "stance": "push",
                   "evidence": [
                       {"kind": "quote", "quote": QUOTE2, "why": "结尾前要记住这个动作"},
                       {"kind": "setting", "name": "信", "why": "设定里有这封信"},
                   ],
                   "action": {"kind": "none", "target": {}, "why": ""},
                   "decision": "", "options": [], "needs_author": True}
        out, rep = ctx.verify_payload(payload, root=tmp)
        ev = out["evidence"]
        check("跨章 quote 命中第二章",
              ev[0].get("verified") is True and ev[0].get("chapter_no") == 2, ev[0])
        check("anchor 带 chapter / para_hash",
              (ev[0].get("anchor") or {}).get("chapter") == 2
              and bool((ev[0].get("anchor") or {}).get("para_hash")), ev[0].get("anchor"))
        from utils import discuss_actions
        paras = [p for p in BODY2.split("\n\n") if p.strip()]
        target_para = next(p for p in paras if "她把信放进抽屉" in p)
        check("para_hash 与段落指纹同源",
              ev[0]["anchor"]["para_hash"] == discuss_actions.para_hash(target_para))
        check("quote 证据带裁判源（已发表正文 rank 3）",
              (ev[0].get("authority") or {}).get("label") == "已发表正文"
              and (ev[0].get("authority") or {}).get("rank") == 3, ev[0].get("authority"))
        check("setting 证据带裁判源（设定词条 rank 2）",
              (ev[1].get("authority") or {}).get("label") == "设定词条"
              and (ev[1].get("authority") or {}).get("rank") == 2, ev[1].get("authority"))
        check("report scope=book_draft", rep.get("scope") == "book_draft", rep)
        # 全失配仍拒
        bad = {"text": "x", "stance": "push",
               "evidence": [{"kind": "quote", "quote": "这一句在全书中不存在。", "why": "编的"}],
               "action": {"kind": "none", "target": {}, "why": ""},
               "decision": "", "options": [], "needs_author": True}
        try:
            ctx.verify_payload(bad, root=tmp)
            raised = False
        except discuss_ai.DiscussAIError as e:
            raised = e.kind == "missing_quote"
        check("跨章全失配 → missing_quote", raised)
        # 给改法但没 quote → 拒
        noq = {"text": "两个改法", "stance": "push",
               "evidence": [{"kind": "setting", "name": "信", "why": "有依据"}],
               "action": {"kind": "none", "target": {}, "why": ""},
               "decision": "", "needs_author": True,
               "options": [{"id": "A", "label": "改法甲",
                            "diff4": {"剧情": "x", "角色": "x", "伏笔账": "x", "代价": "x"}},
                           {"id": "B", "label": "改法乙",
                            "diff4": {"剧情": "x", "角色": "x", "伏笔账": "x", "代价": "x"}}]}
        try:
            ctx.verify_payload(noq, root=tmp)
            raised2 = False
        except discuss_ai.DiscussAIError as e:
            raised2 = e.kind == "missing_quote"
        check("成稿期给 options 却无 quote → missing_quote", raised2)
        # 带 quote 的 options 通过
        okq = dict(noq, evidence=[{"kind": "quote", "quote": QUOTE2, "why": "原句"}])
        out2, _ = ctx.verify_payload(okq, root=tmp)
        check("带 quote 的 options 通过", out2["evidence"][0]["verified"] is True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


class _Client:
    provider = "stub"
    model = "stub"

    def __init__(self, payload):
        self.payload = payload

    def _post_chat(self, messages, temperature=None, max_tokens=None):
        return (json.dumps(self.payload, ensure_ascii=False),
                {"prompt_tokens": 10, "completion_tokens": 5}, "stub", "stop")


def case_run_turn_and_report():
    print("\n[4] 真跑一轮：run_turn 走第三语境；只读报告跨章核验")
    tmp = make_root(total=2)
    try:
        discussion.open_thread("book", "结尾", "", tmp)
        payload = {"text": "第二章的信是结尾的锚。", "stance": "push",
                   "evidence": [{"kind": "quote", "quote": QUOTE2,
                                 "why": "结尾前要记住这个动作"}],
                   "action": {"kind": "none", "target": {}, "why": ""},
                   "decision": "", "options": [], "needs_author": True}
        res = discuss_ai.run_turn(_Client(payload), "book", "结尾", "", root=tmp)
        check("run_turn 成功且 verify.scope=book_draft",
              (res.get("verify") or {}).get("scope") == "book_draft", res.get("verify"))
        check("run_turn 返回的 evidence 带锚与 authority",
              (res.get("evidence") or [{}])[0].get("anchor", {}).get("chapter") == 2
              and (res.get("evidence") or [{}])[0].get("authority", {}).get("rank") == 3,
              res.get("evidence"))
        rep = ev_rpt.build(tmp, chapter="book")
        th = next((t for t in rep["threads"] if t["topic"] == "结尾"), {})
        check("evidence_verify_report 跨章核到 verified=true",
              (th.get("evidence") or [{}])[0].get("verified") is True,
              (th.get("evidence") or [{}])[0:1])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    print("=" * 66)
    print("成稿期书级讨论 P0·第一刀")
    print("=" * 66)
    for fn in (case_context_selection, case_background_and_rejection,
               case_cross_chapter_verify, case_run_turn_and_report):
        fn()
    print("-" * 66)
    print("通过 %d / 失败 %d" % (len(PASS), len(FAIL)))
    if FAIL:
        print("未通过：" + "、".join(FAIL))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
