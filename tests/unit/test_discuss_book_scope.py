# -*- coding: utf-8 -*-
"""写作讨论（书级语境，方案 D）判据，2026-12-02。

## 要验的是什么

作者拍板：写作讨论**不是**"第 0 章"，它讨论的是"写什么"，发生在开写之前 ——
没有章、没有正文、常常连素材都没有。所以：

1. **章级行为一个字不许变**（既有 239 条讨论判据是基线，本文件只补书级）
2. 书级有独立的目录（`data/discuss/book/`），不污染章号
3. 书级的背景里**读到的**是：已答内容 + 设定（可空）+ 大纲（可空）+ 旧结论
4. 书级**禁止 quote 证据**：出现了就降级成 setting，**不拒绝整轮**
5. 没有素材时不能说"有素材"；没设定时不能说"有设定"（不许假装）
6. 两种语境共用同一套多轮机制（历史 / 压缩 / 叫停）

用法：python tests/unit/test_discuss_book_scope.py
"""
import io
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from utils import discuss_ai, discuss_context, discussion               # noqa: E402
import nf_api                                                          # noqa: E402
from nf_api_domains import discuss_thread as dom                       # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  → " + str(detail)[:220]) if detail else ""))


def safe(name, fn, *args, **kwargs):
    """跑一个可能抛异常的断言。

    ## 为什么需要（2026-12-02 实测教训）
    `scope_key("book")` 在书级逻辑被改坏时会抛 `ValueError`。原来它直接崩掉整个
    测试进程 —— 脚本没有 FAIL 行，也没有汇总，**看起来像"什么都没发生"**。
    一轮反证因此被误读成"没抓到"，其实抓到了，只是**崩了**。

    判据崩了必须是**失败**，不是静默退出。
    """
    try:
        return fn(*args, **kwargs)
    except Exception as e:                                     # noqa: BLE001
        FAIL.append(name)
        print("  [FAIL] %s  → 抛异常 %s: %s" % (name, type(e).__name__, str(e)[:160]))
        return None


def sandbox():
    tmp = Path(tempfile.mkdtemp(prefix="nf_book_"))
    for d in ("data/setting", "data/outline", "data/discuss"):
        (tmp / d).mkdir(parents=True)
    return tmp


# ====================================================================== B1
def case_scope():
    print("\n[B1] 作用域：书级有独立目录，不污染章号")
    check("B1 is_book_scope('book')", discussion.is_book_scope("book"))
    check("B1 is_book_scope(0)", discussion.is_book_scope(0))
    check("B1 is_book_scope(None)", discussion.is_book_scope(None))
    check("B1 is_book_scope(3) 为假", not discussion.is_book_scope(3))
    check("B1 scope_key('book') == 'book'",
          safe("B1 scope_key('book')", discussion.scope_key, "book") == "book")
    check("B1 scope_key(3) == '03'",
          safe("B1 scope_key(3)", discussion.scope_key, 3) == "03")
    check("B1 scope_value('book') == 'book'",
          safe("B1 scope_value('book')", discussion.scope_value, "book") == "book")
    check("B1 scope_value(3) == 3（章级仍是整数，不许变字符串）",
          discussion.scope_value(3) == 3 and isinstance(discussion.scope_value(3), int))
    check("B1 scope_label 书级", discussion.scope_label("book") == "整本书")
    check("B1 scope_label 章级", discussion.scope_label(3) == "第 3 章")


# ====================================================================== B2
def case_paths():
    print("\n[B2] 路径：书级落 data/discuss/book/")
    tmp = sandbox()
    try:
        md_b, js_b = discussion.thread_paths("book", "写什么", tmp)
        md_3, js_3 = discussion.thread_paths(3, "这一章", tmp)
        check("B2 书级目录是 discuss/book",
              md_b.parent.name == "book", md_b.parent.as_posix())
        check("B2 章级目录是 03", md_3.parent.name == "03", md_3.parent.as_posix())
        check("B2 两者不冲突", md_b.parent != md_3.parent)

        md, js = discussion.open_thread("book", "写什么", "先定要写什么故事", tmp)
        check("B2 书级讨论能开（不抛 ValueError）", js.is_file(), js.as_posix())
        st = json.loads(js.read_text(encoding="utf-8"))
        check("B2 状态里的 chapter 是 'book'", st.get("chapter") == "book", st.get("chapter"))
        check("B2 讨论稿标题写“整本书讨论”",
              "整本书讨论" in md.read_text(encoding="utf-8"),
              md.read_text(encoding="utf-8")[:40])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ====================================================================== B3
def case_listing():
    print("\n[B3] 列表：书级与章级能共存，排序不崩")
    tmp = sandbox()
    try:
        discussion.open_thread("book", "写什么", "", tmp)
        discussion.open_thread(2, "第二章", "", tmp)
        discussion.open_thread(10, "第十章", "", tmp)
        all_t = discussion.list_threads(None, tmp)
        check("B3 全书列表含 3 篇（书级 + 2 章）", len(all_t) == 3, len(all_t))
        check("B3 书级排在章级之前",
              str(all_t[0].get("chapter")) == "book", [x.get("chapter") for x in all_t])
        only_book = discussion.list_threads("book", tmp)
        check("B3 只取书级 = 1 篇", len(only_book) == 1, len(only_book))
        only_2 = discussion.list_threads(2, tmp)
        check("B3 只取第 2 章 = 1 篇", len(only_2) == 1, len(only_2))
        # 排序不许因 "book" 而崩（原实现 int("book") 会抛）
        check("B3 排序没崩", isinstance(all_t, list))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ====================================================================== B4
def case_context_pick():
    print("\n[B4] 语境选择：章级 → ChapterContext，书级 → BookContext")
    tmp = sandbox()
    try:
        c1 = discuss_context.for_chapter(3, tmp)
        c2 = discuss_context.for_chapter("book", tmp)
        check("B4 章级拿到 ChapterContext", isinstance(c1, discuss_context.ChapterContext))
        check("B4 书级拿到 BookContext", isinstance(c2, discuss_context.BookContext))
        check("B4 两者 scope 不同", c1.scope == "chapter" and c2.scope == "book")
        check("B4 0 也当书级", isinstance(discuss_context.for_chapter(0, tmp),
                                          discuss_context.BookContext))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ====================================================================== B5
def case_empty_book():
    print("\n[B5] 空书：什么素材都没有时，不许假装有")
    tmp = sandbox()
    try:
        ctx = discuss_context.for_chapter("book", tmp)
        bg = ctx.background("写什么", root=tmp)
        check("B5 说清是“开写之前的写作讨论”", "开写之前" in bg, bg[:200])
        check("B5 明说还没答过问卷", "还没有答过问卷" in bg, bg[:600])
        check("B5 明说没有设定集", "没有设定集" in bg, bg[:900])
        check("B5 明说没有大纲", "还没有整体大纲" in bg, bg[:1200])
        check("B5 禁止 quote，并说清原因",
              "不要输出 `kind: quote`" in bg, bg[-400:])
        # 反证：不许假装有
        check("B5 不许出现“已有设定集摘要”", "已有设定集摘要" not in bg)
        check("B5 不许出现“已有整体大纲”", "已有整体大纲" not in bg)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ====================================================================== B6
def case_with_spec_and_setting():
    print("\n[B6] 有规格书/设定集/大纲时，全都读得到")
    tmp = sandbox()
    cwd = os.getcwd()
    try:
        # 规格书
        from utils import briefing
        spec = {
            "plan": {"title": "本格推理 · 密室拼图", "tags": ["推理", "密室"]},
            "answers": {"q_tone": {"mode": "pick", "oid": 0},
                        "q_pov": {"mode": "pick", "oid": 1}},
            "brain": "修表匠。所有坏表停在同一时刻。",
            "characters": [{"id": "c1", "name": "沈砚", "role": "落魄机关术师"}],
            "entities": [{"name": "废屋", "cat": "地点", "desc": "城西老宅"}],
        }
        ok, msg = briefing.save_spec(spec, tmp)
        check("B6 规格书已存", ok, msg)
        ok2, msg2, _st = briefing.apply_to_setting(root=tmp)
        check("B6 设定集已生成", ok2, msg2)
        (tmp / "data" / "outline" / "global.md").write_text(
            "# 整体大纲\n## 起\n沈砚在废屋发现图纸。\n", encoding="utf-8")

        ctx = discuss_context.for_chapter("book", tmp)
        bg = ctx.background("写什么", root=tmp)
        check("B6 读到答题结论（冷峻克制）", "冷峻克制" in bg, bg[:900])
        check("B6 读到方案底子", "本格推理" in bg, bg[:900])
        check("B6 读到作者原话", "修表匠" in bg, bg[:1600])
        check("B6 读到设定集摘要", "已有设定集摘要" in bg, bg[:2400])
        check("B6 读到角色", "沈砚" in bg, bg[:2400])
        check("B6 读到大纲", "已有整体大纲" in bg, bg[:4000])
        check("B6 仍然禁止 quote", "不要输出 `kind: quote`" in bg, bg[-400:])
    finally:
        os.chdir(cwd)
        shutil.rmtree(tmp, ignore_errors=True)


# ====================================================================== B7
def case_evidence():
    print("\n[B7] 证据：书级把 quote 降级，不拒绝整轮")
    tmp = sandbox()
    try:
        ctx = discuss_context.for_chapter("book", tmp)
        payload = {"stance": "push", "say": "我认为该先定主角动机",
                   "evidence": [
                       {"kind": "quote", "quote": "他看到石头里封着一句话"},
                       {"kind": "setting", "name": "沈砚"},
                   ]}
        out, report = ctx.verify_payload(payload, root=tmp)
        check("B7 不抛异常（章级这里会因“一条都没命中”整轮拒绝）",
              isinstance(out, dict))
        kinds = [e.get("kind") for e in out["evidence"]]
        check("B7 quote 被降级成 setting", "quote" not in kinds, kinds)
        check("B7 保留了“从什么降级”的痕迹",
              out["evidence"][0].get("downgraded_from") == "quote",
              out["evidence"][0])
        check("B7 setting 那条原样保留", out["evidence"][1].get("kind") == "setting")
        check("B7 report 记了降级条数", report.get("downgraded_quotes") == 1, report)

        empty = {"stance": "push", "say": "还没定", "evidence": []}
        out2, report2 = ctx.verify_payload(empty, root=tmp)
        check("B7 空证据也不报错", report2.get("total") == 0, report2)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ====================================================================== B8
def case_multi_turn():
    print("\n[B8] 多轮：书级与章级共用同一套历史/压缩机制")
    tmp = sandbox()
    try:
        discussion.open_thread("book", "写什么", "", tmp)
        discussion.append_round("book", "写什么", "author", "我想写一个修表匠", tmp)
        discussion.append_round("book", "写什么", "ai", "那他为什么修表？", tmp)
        sess = discussion.load_session("book", "写什么", tmp)
        msgs = sess.get("messages") or []
        check("B8 两轮都进了会话", len(msgs) == 2, len(msgs))
        check("B8 会话里的 chapter 是 book", sess.get("chapter") == "book",
              sess.get("chapter"))

        hist, omitted = discussion.session_messages("book", "写什么", tmp, keep=10)
        check("B8 session_messages 能取书级历史", len(hist) == 2, len(hist))
        check("B8 没说漏掉轮次", not omitted, omitted)

        # 多轮装配真的能跑（不调模型，只装配）
        ms, meta = discuss_ai.build_messages("book", "写什么", root=tmp)
        check("B8 build_messages 书级不崩", isinstance(ms, list) and len(ms) >= 3, len(ms))
        check("B8 meta 标明 scope=book", meta.get("scope") == "book", meta)
        check("B8 历史 2 轮进了 messages", meta.get("history") == 2, meta.get("history"))
        check("B8 书级 body_chars 为 0（没有正文）",
              meta.get("body_chars") == 0, meta.get("body_chars"))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ====================================================================== B9
def case_chapter_unchanged():
    print("\n[B9] 章级行为没被改坏（回归）")
    tmp = sandbox()
    try:
        (tmp / "data" / "outline" / "chapters").mkdir(parents=True)
        (tmp / "data" / "chapters" / "raw").mkdir(parents=True)
        (tmp / "data" / "outline" / "chapters" / "03.md").write_text(
            "- 本章概述：沈砚进废屋\n- 涉及角色：沈砚\n", encoding="utf-8")
        (tmp / "data" / "chapters" / "raw" / "03.md").write_text(
            "沈砚推门进去，屋里的灰在光里浮着。\n", encoding="utf-8")
        discussion.open_thread(3, "这一章怎么改", "", tmp)

        ms, meta = discuss_ai.build_messages(3, "这一章怎么改", root=tmp)
        bg = ms[1]["content"]
        check("B9 章级背景仍写“第 3 章”", "第 3 章" in bg, bg[:80])
        check("B9 仍读本章大纲", "本章大纲" in bg)
        check("B9 仍读本章正文", "本章正文" in bg and "沈砚推门进去" in bg)
        check("B9 仍要求 quote 逐字命中", "引用必须逐字来自这里" in bg)
        check("B9 meta scope=chapter", meta.get("scope") == "chapter", meta)
        check("B9 body_chars 有值", meta.get("body_chars", 0) > 0, meta.get("body_chars"))

        # 章级证据校验仍然严格（没命中 → 整轮拒绝）
        ctx = discuss_context.for_chapter(3, tmp)
        try:
            ctx.verify_payload({"stance": "push", "say": "x",
                                "evidence": [{"kind": "quote", "quote": "这句话不在正文里"}]},
                               root=tmp)
            rejected = False
        except Exception:                                      # noqa: BLE001
            rejected = True
        check("B9 章级引文没命中仍**整轮拒绝**（行为未变）", rejected)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ====================================================================== B10
class H:
    """最小 handler 替身：`_query()` + headers（读接口只需要 query）。"""

    def __init__(self, query=None):
        self.headers = {}
        self._q = query or {}

    def _query(self):
        return {k: [v] for k, v in self._q.items()}


def case_read_book():
    """`GET /discuss/read?chapter=book`（2026-12-03 回归）。

    病根：handler 里 `int(chapter)` 硬转，`"book"` → ValueError → 400。
    写作讨论页因此**永远显示“这条讨论还没有内容”**（列表写着 4 轮，正文区空白），
    作者的判断是“折叠把内容藏起来了”。这条判据钉住三件事：
    书级能读、返回结构化轮次与下一步、章级/非法章节号的行为没被顺手改坏。
    """
    print("\n[B10] /discuss/read 支持书级（作者 2026-12-03 的“内容看不见”）")
    tmp = sandbox()
    orig_root = nf_api.ROOT
    nf_api.ROOT = tmp
    try:
        discussion.open_thread("book", "这本书写什么", "问题", root=str(tmp))
        discussion.append_round("book", "这本书写什么", "author", "作者一", root=str(tmp))
        discussion.append_round("book", "这本书写什么", "ai", "AI 一", root=str(tmp))

        code, data = dom.handle_discuss_read(
            H({"chapter": "book", "topic": "这本书写什么"}))
        check("B10 书级读讨论 200（原来 int('book') 直接 400）", code == 200, (code, data))
        check("B10 chapter 回写 book", (data or {}).get("chapter") == "book",
              (data or {}).get("chapter"))
        msgs = (data or {}).get("messages") or []
        check("B10 返回结构化轮次（2 轮）", len(msgs) == 2, len(msgs))
        check("B10 轮次带角色与时间",
              msgs and msgs[0].get("role") == "author" and bool(msgs[0].get("at")), msgs[:1])
        check("B10 返回下一步（AI 刚说完 → 轮到作者）",
              ((data or {}).get("next_step") or {}).get("role") == "author",
              (data or {}).get("next_step"))
        check("B10 仍返回人读原文", "作者一" in ((data or {}).get("text") or ""),
              ((data or {}).get("text") or "")[:40])

        discussion.open_thread(3, "第三章怎么改", "", tmp)
        code2, data2 = dom.handle_discuss_read(
            H({"chapter": "3", "topic": "第三章怎么改"}))
        check("B10 章级仍可读且 chapter 是整数 3",
              code2 == 200 and (data2 or {}).get("chapter") == 3,
              (code2, (data2 or {}).get("chapter")))

        code3, data3 = dom.handle_discuss_read(H({"chapter": "abc", "topic": "x"}))
        check("B10 非法章节号仍 400（不静默当成书级）",
              code3 == 400 and "book" in str((data3 or {}).get("error") or ""), (code3, data3))
    finally:
        nf_api.ROOT = orig_root
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    print("=" * 68)
    print("  写作讨论（书级语境，方案 D）")
    print("=" * 68)
    case_scope()
    case_paths()
    case_listing()
    case_context_pick()
    case_empty_book()
    case_with_spec_and_setting()
    case_evidence()
    case_multi_turn()
    case_chapter_unchanged()
    case_read_book()
    print("\n" + "=" * 68)
    print("  通过 %d / 失败 %d" % (len(PASS), len(FAIL)))
    for f in FAIL:
        print("   x " + f)
    print("=" * 68)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
