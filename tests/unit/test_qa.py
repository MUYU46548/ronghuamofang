# -*- coding: utf-8 -*-
"""写作讨论问答（P0-A：数据层 + AI 出题 + 六态 + 并进，2026-12-30）。

锁：
1. 题面硬闸（照方寸 qnDeckSpec）：选项 ≥2 ≤4 / d·daily·rollback / line·now·notAnswer·src·opinion 缺一拒；
   `src` 必须指名来源类型；`opinion` 必须点名存在的选项键 + 数字或路径；
2. 六态作答：pick/amend/reject(理由可空)/askback(必填)/skip/self；history append-only；
   `answered` 只算 pick/amend 的不同题（答一题算一题）；重复作答不改计数只加记录；
3. 数据隔离：book 落 `data/qa/`、general 落 `data/preferences/`；`switch_book.ITEMS` 含 `qa`、
   不含 `preferences`；`_move_items` 实测 qa 跟着走、preferences 留在原地；
4. summary 分类（已锁定 / 未决(反问+未答) / 你自判 / 已否 / 已跳过）；
5. 并进：只取 pick/amend；未答/被否/反问/跳过/自判不进；target=discuss 写已定稿书级讨论；
   target=spec 再并进 spec.json；总则卷拒绝；重复并进不重复累计结论；
6. AI 出题（桩 client）：>6 题（不再 ≤6）/ 与已有题重复丢弃并报告 / 缺出处 or 缺字段 → 不落盘 /
   截断 → 不落盘；repose 旧版归档到 variants、字段替换；上下文缺什么说什么；
7. 不读不写方寸：模块里不出现 fangcun/task-data 调用（源码自查）。

用法：python tests/unit/test_qa.py
"""
import io
import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from utils import qa                                         # noqa: E402
from utils import qa_ai                                      # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  -> " + str(detail)[:240]) if detail else ""))


def _json(p, obj):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


def make_root():
    tmp = Path(tempfile.mkdtemp(prefix="nf_qa_"))
    (tmp / "config").mkdir()
    (tmp / "config" / "project.yaml").write_text(
        "book:\n  name: 测试书\n  chapters: 2\n", encoding="utf-8")
    (tmp / "config" / "system.yaml").write_text(
        "engine: dsh\ndsh:\n  profile: headless\nchapter:\n  target_words: [4000, 7200]\n",
        encoding="utf-8")
    return tmp


def opt(k, t):
    return {"k": k, "t": t, "d": "%s 是什么 + 代价" % t,
            "daily": "选 %s 之后明天会看到 %s" % (k, t),
            "rollback": "改选别的即可（%s）" % k}


def good_q(qid="Q1", ask=None, src=None, opinion=None, options=None):
    return {
        "id": qid,
        "nav": "基调",
        "ask": ask or ("这道题要定的是：%s 怎么走？" % qid),
        "now": "现在还没定（现状样例）",
        "options": options if options is not None else [
            opt("A", "保守推进"), opt("B", "冒险推进")],
        "opinion": opinion if opinion is not None
        else "A：主角前 3 章都靠保守推进（data/setting/setting.json）",
        "notAnswer": "不答：写作时模型自己猜，容易偏",
        "line": "选 A 后出现与保守取向相反的章节走向即违约",
        "src": src if src is not None else "讨论《写什么》第 3 轮：作者原话",
        "look": "",
    }


def good_deck(n=2):
    return {"title": "测试问答第 1 卷",
            "questions": [good_q("Q%d" % i) for i in range(1, n + 1)]}


class StubClient:
    """单轮桩：按顺序返回预设 (text, finish)；记录调用。"""

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = 0
        self.last_messages = None

    def _post_chat(self, messages, temperature=None, max_tokens=None):
        self.calls += 1
        self.last_messages = messages
        reply = self.replies.pop(0) if self.replies else "{}"
        if isinstance(reply, tuple):
            text, finish = reply
        else:
            text, finish = reply, "stop"
        return text, {"prompt_tokens": 100, "completion_tokens": 50}, "fake-model", finish


def case_validate():
    print("\n[1] 题面硬闸（照方寸 qnDeckSpec）")
    deck, issues = qa.validate_deck_spec(good_deck(2), "book")
    check("好题面通过（2 题）", not issues and deck and len(deck["questions"]) == 2, issues)
    check("选项键规整 A/B", [o["k"] for o in deck["questions"][0]["options"]] == ["A", "B"])
    check("题号规整 Q1/Q2", [q["id"] for q in deck["questions"]] == ["Q1", "Q2"])

    base = good_q()
    bads = [
        ("缺 options", {**base, "options": []}),
        ("只有 1 个选项", {**base, "options": [opt("A", "x")]}),
        ("5 个选项（超上限 4）", {**base, "options": [opt(k, "x%d" % i)
                                                    for i, k in enumerate("ABCDE")]}),
        ("选项缺 d（代价）", {**base, "options": [{"k": "A", "t": "x", "daily": "d", "rollback": "r"},
                                                opt("B", "y")]}),
        ("选项缺 daily", {**base, "options": [{"k": "A", "t": "x", "d": "d", "rollback": "r"},
                                             opt("B", "y")]}),
        ("选项缺 rollback", {**base, "options": [{"k": "A", "t": "x", "d": "d", "daily": "y"},
                                                opt("B", "z")]}),
        ("缺 line", {k: v for k, v in base.items() if k != "line"}),
        ("缺 now", {k: v for k, v in base.items() if k != "now"}),
        ("缺 notAnswer", {k: v for k, v in base.items() if k != "notAnswer"}),
        ("缺 src", {k: v for k, v in base.items() if k != "src"}),
        ("src 没指名来源类型", {**base, "src": "我觉得这里有点问题"}),
        ("缺 opinion", {k: v for k, v in base.items() if k != "opinion"}),
        ("opinion 不点名选项键", {**base, "opinion": "都行，看你"}),
        ("opinion 点名了不存在的键", {**base, "opinion": "C：我觉得 1 条"}),
        ("opinion 没数字/路径", {**base, "opinion": "A：感觉更好"}),
        ("缺 ask 题干", {**base, "ask": ""}),
    ]
    for name, q in bads:
        _deck, its = qa.validate_deck_spec({"title": "t", "questions": [q]}, "book")
        check("拒收：" + name, bool(its), its[:1])
    # 同卷重复题干
    dup = {"title": "t", "questions": [good_q("Q1", ask="同一个问题？"),
                                       good_q("Q2", ask="同一个问题？")]}
    _deck, its = qa.validate_deck_spec(dup, "book")
    check("拒收：同卷重复题干", bool(its) and any("重复" in x for x in its), its)
    # 题量上限：80 OK、81 拒
    big = {"title": "大卷", "questions": [good_q("Q%d" % i, ask="第 %d 问？" % i)
                                          for i in range(1, 82)]}
    _deck, its = qa.validate_deck_spec(big, "book")
    check("81 题超过单卷上限 80 → 拒", bool(its) and any("80" in x for x in its), its[:2])
    big["questions"] = big["questions"][:80]
    _deck2, its2 = qa.validate_deck_spec(big, "book")
    check("80 题可以过（题量放宽，不再 ≤6）", not its2, its2[:2])
    # 中文别名 kind 不需要；但缺 id 自动补 Qn
    auto = {"title": "t", "questions": [{**good_q(), "id": "x"}]}
    d3, its3 = qa.validate_deck_spec(auto, "book")
    check("题号不合法自动规整为 Q1", not its3 and d3["questions"][0]["id"] == "Q1", its3)


def case_scope_and_save():
    print("\n[2] 读写 / 列表 / 作用域隔离 / 换书归档")
    tmp = make_root()
    try:
        d, issues = qa.validate_deck_spec(good_deck(2), "book")
        check("题面校验通过", not issues, issues)
        saved = qa.save_deck(tmp, "book", d, mode="batch", source={"by": "ai"})
        did = saved["id"]
        check("书内 deck 落 data/qa/decks/", (tmp / "data" / "qa" / "decks" / (did + ".json")).is_file())
        check("书内 answers 文件同时建好",
              (tmp / "data" / "qa" / "answers" / (did + ".json")).is_file())
        check("deck 带 scope=book / mode / created_at",
              saved.get("scope") == "book" and saved.get("mode") == "batch"
              and bool(saved.get("created_at")), saved.get("scope"))
        # 总则 scope 落 data/preferences（不落 data/qa）
        dg, _ = qa.validate_deck_spec(good_deck(1), "general")
        g = qa.save_deck(tmp, "general", dg, mode="step")
        check("总则 deck 落 data/preferences/decks/",
              (tmp / "data" / "preferences" / "decks" / (g["id"] + ".json")).is_file())
        check("总则不会落 data/qa/",
              not (tmp / "data" / "qa" / "decks" / (g["id"] + ".json")).exists())
        check("mode step 保存成功", g.get("mode") == "step")
        bad_mode = False
        try:
            qa.save_deck(tmp, "book", d, mode="weird")
        except qa.QaError:
            bad_mode = True
        check("非法 mode 拒收", bad_mode)
        # 列表与读
        lst = qa.list_decks(tmp, "book")
        check("list_decks 只有本书 1 卷", len(lst) == 1 and lst[0]["id"] == did, lst)
        check("list 计数：total 2 answered 0",
              lst[0]["total"] == 2 and lst[0]["answered"] == 0, lst[0])
        rd = qa.read_deck(tmp, "book", did)
        check("read_deck 带出每题 state=open 与 summary",
              all(q["state"] == "open" for q in rd["deck"]["questions"])
              and len(rd["summary"]["open"]) == 2, rd["summary"])
        # 缺卷 404 语义
        missing = False
        try:
            qa.read_deck(tmp, "book", "qa-nope-0000")
        except qa.QaError as e:
            missing = (e.code == "not_found")
        check("读不存在的卷 → QaError(not_found)", missing)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def case_switch_items():
    print("\n[3] 换书归档：qa 跟着走、preferences 不搬")
    import switch_book as sb
    check("switch_book.ITEMS 含 qa", "qa" in sb.ITEMS, sb.ITEMS)
    check("switch_book.ITEMS 不含 preferences（总则跨书）",
          "preferences" not in sb.ITEMS, sb.ITEMS)
    tmp = make_root()
    try:
        src = tmp / "data"
        (src / "qa" / "decks").mkdir(parents=True)
        (src / "qa" / "decks" / "a.json").write_text("{}", encoding="utf-8")
        (src / "preferences" / "decks").mkdir(parents=True)
        (src / "preferences" / "decks" / "g.json").write_text("{}", encoding="utf-8")
        dest = tmp / "book_archive"
        moved = sb._move_items(src, dest)
        check("_move_items 返回含 qa", "qa" in moved, moved)
        check("书档里有 qa", (dest / "qa" / "decks" / "a.json").is_file())
        check("书档里没有 preferences（不搬）", not (dest / "preferences").exists())
        check("preferences 留在工作区（换书不丢）",
              (src / "preferences" / "decks" / "g.json").is_file())
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def case_six_states():
    print("\n[4] 六态作答 + 记录 + 计数（答一题算一题）")
    tmp = make_root()
    try:
        d, _ = qa.validate_deck_spec(good_deck(3), "book")
        saved = qa.save_deck(tmp, "book", d, mode="batch")
        did = saved["id"]
        # pick
        r1 = qa.answer(tmp, "book", did, "Q1", kind="pick", k="a")
        check("pick 小写 k 规整成 A", r1["event"]["k"] == "A"
              and r1["event"]["option_t"] == "保守推进", r1["event"])
        check("pick 后 answered=1", r1["answered"] == 1 and r1["total"] == 3, r1)
        check("事件带 at / ask / nav 快照",
              bool(r1["event"]["at"]) and bool(r1["event"]["ask"])
              and r1["event"]["nav"] == "基调", r1["event"])
        # amend
        r2 = qa.answer(tmp, "book", did, "Q2", kind="amend", text="我自己改一句说法")
        check("amend 后 answered=2", r2["answered"] == 2, r2)
        # reject（理由可空，否定某个选项）
        r3 = qa.answer(tmp, "book", did, "Q3", kind="reject", k="B", reason="")
        check("reject 空理由也收（理由可选）", r3["event"]["kind"] == "reject"
              and r3["event"]["k"] == "B" and r3["event"]["reason"] == "", r3["event"])
        check("reject 不算已答（answered 仍 2）", r3["answered"] == 2, r3)
        # reject 整题（不给 k）
        r4 = qa.answer(tmp, "book", did, "Q3", kind="reject", text="整题不成立")
        check("reject 不给 k = 否定整题", r4["event"]["k"] == "" and r4["event"]["text"] == "整题不成立",
              r4["event"])
        # askback 必填 / 空拒
        empty_ask = False
        try:
            qa.answer(tmp, "book", did, "Q3", kind="askback", text="")
        except qa.QaError:
            empty_ask = True
        check("askback 空理由拒收", empty_ask)
        r5 = qa.answer(tmp, "book", did, "Q3", kind="askback", text="这题问错了：应该先问读者是谁")
        check("askback 落记录", r5["event"]["kind"] == "askback"
              and "读者是谁" in r5["event"]["text"], r5["event"])
        # skip / self
        r6 = qa.answer(tmp, "book", did, "Q1", kind="skip", text="先跳过")
        check("skip 记进 history；Q1 当前态变 skip → answered 只算当前 pick/amend（2→1）",
              r6["event"]["kind"] == "skip" and r6["answered"] == 1
              and len(r6["history"]) == 2, r6)
        r7 = qa.answer(tmp, "book", did, "Q2", kind="self", text="我自己定了，不再问")
        check("self 记进 history；Q2 当前态变 self → answered=0",
              r7["event"]["kind"] == "self" and r7["answered"] == 0
              and len(r7["history"]) == 2, r7)
        # 同题再答：只加记录不改计数
        r8 = qa.answer(tmp, "book", did, "Q1", kind="pick", k="B")
        check("同题再 pick：history 3 条、answered=1（不重复计数 —— 答一题算一题）",
              r8["answered"] == 1 and len(r8["history"]) == 3
              and r8["current"]["k"] == "B", r8)
        # 非法输入
        for label, kwargs in (
                ("pick 不存在的选项", dict(kind="pick", k="Z")),
                ("pick 缺 k", dict(kind="pick")),
                ("amend 空文本", dict(kind="amend", text="")),
                ("reject 不存在的选项", dict(kind="reject", k="Z")),
                ("未知 kind", dict(kind="whatever"))):
            bad = False
            try:
                qa.answer(tmp, "book", did, "Q3", **kwargs)
            except qa.QaError:
                bad = True
            check("拒收：" + label, bad)
        # 持久化 + summary
        rd = qa.read_deck(tmp, "book", did)
        s = rd["summary"]
        check("summary：已锁定 1（Q1 最后是 pick）", len(s["locked"]) == 1
              and s["locked"][0]["qid"] == "Q1", s["locked"])
        check("summary：askback 1 / self 1 / skipped 0（Q1 后来被重新 pick）/ open 0",
              len(s["askback"]) == 1 and len(s["self"]) == 1
              and len(s["skipped"]) == 0 and len(s["open"]) == 0,
              {k: len(v) for k, v in s.items()})
        check("answer_count 只算 pick/amend 的不同题 = 1（Q1 是 pick；Q2 最后是 self）",
              qa.answer_count(tmp, "book", did) == 1, qa.answer_count(tmp, "book", did))
        # 原文件 history 持久化
        ans_file = json.loads((tmp / "data" / "qa" / "answers" / (did + ".json"))
                             .read_text(encoding="utf-8"))
        check("answers 文件保留每题 history",
              len(ans_file["answers"]["Q1"]["history"]) == 3
              and len(ans_file["answers"]["Q2"]["history"]) == 2, ans_file["answers"].keys())
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def case_merge():
    print("\n[5] 并进书级讨论定稿 / 规格书（只取 pick/amend）")
    tmp = make_root()
    try:
        d, _ = qa.validate_deck_spec(good_deck(5), "book")
        saved = qa.save_deck(tmp, "book", d, mode="batch")
        did = saved["id"]
        # 没有任何已答题（只有 reject/未答）→ 拒
        qa.answer(tmp, "book", did, "Q1", kind="reject", k="A", reason="")
        no_locked = False
        try:
            qa.merge_deck(tmp, "book", did, target="discuss")
        except qa.QaError as e:
            no_locked = "还没有已答" in str(e)
        check("没有已答题时并进 → 拒（未答/被否不进）", no_locked)
        # 作答：Q1 pick、Q2 amend、Q3 askback、Q4 self、Q5 未答
        qa.answer(tmp, "book", did, "Q1", kind="pick", k="B")
        qa.answer(tmp, "book", did, "Q2", kind="amend", text="我要这么写")
        qa.answer(tmp, "book", did, "Q3", kind="askback", text="问错了")
        qa.answer(tmp, "book", did, "Q4", kind="self", text="我自判")
        res = qa.merge_deck(tmp, "book", did, target="discuss")
        check("并进成功且只取 2 条（pick+amend）", res["locked"] == 2
              and len(res["lines"]) == 2, res["lines"])
        blob = "\n".join(res["lines"])
        check("并进行带 Q1 选择与 Q2 改一句", "Q1" in blob and "B." in blob
              and "我要这么写" in blob, blob)
        check("未答/被否/反问/自判都没进",
              "问错了" not in blob and "我自判" not in blob and "Q5" not in blob
              and "Q3" not in blob and "Q4" not in blob, blob)
        # 讨论文件真落 data/discuss/book/ 且已定稿
        disc_dir = tmp / "data" / "discuss" / "book"
        jss = [p for p in disc_dir.glob("*.json") if not p.name.endswith(".actions.json")]
        check("书级讨论 json 落盘", len(jss) == 1, [p.name for p in jss])
        st = json.loads(jss[0].read_text(encoding="utf-8")) if jss else {}
        check("讨论状态 decided 且 constraints.must 有 2 行",
              st.get("status") == "decided"
              and len((st.get("constraints") or {}).get("must") or []) == 2, st)
        md = jss[0].with_suffix(".md") if jss else None
        check("讨论稿 md 有 【结论】", bool(md and md.is_file()
              and "【结论】" in md.read_text(encoding="utf-8")))
        # target=spec：并进规格书
        res2 = qa.merge_deck(tmp, "book", did, target="spec")
        spec_p = tmp / "data" / "spec" / "spec.json"
        check("并进规格书 → data/spec/spec.json 出现", spec_p.is_file(), str(spec_p))
        spec = json.loads(spec_p.read_text(encoding="utf-8")) if spec_p.is_file() else {}
        rules = (spec.get("brain") or {}).get("rules") or []
        check("规格书 brain.rules 收进 2 行（带来源 tag）",
              len(rules) == 2 and all("写作讨论" in str(r) for r in rules), rules)
        check("规格书里没混进未答/被否/反问",
              all("问错了" not in str(r) and "我自判" not in str(r) for r in rules), rules)
        # 重复并进幂等（不重复累计行 / 不重复结论段）
        res3 = qa.merge_deck(tmp, "book", did, target="discuss")
        jss = [p for p in disc_dir.glob("*.json") if not p.name.endswith(".actions.json")]
        st2 = json.loads(jss[0].read_text(encoding="utf-8")) if jss else {}
        check("重复并进：constraints 仍 2 行", len((st2.get("constraints") or {}).get("must") or []) == 2)
        md_txt = jss[0].with_suffix(".md").read_text(encoding="utf-8") if jss else ""
        check("重复并进：md 只有一段“## 【结论】”", md_txt.count("## 【结论】") == 1,
              md_txt.count("## 【结论】"))
        # 总则拒绝并进
        dg, _ = qa.validate_deck_spec(good_deck(1), "general")
        g = qa.save_deck(tmp, "general", dg, mode="step")
        qa.answer(tmp, "general", g["id"], "Q1", kind="pick", k="A")
        gen_merge_fail = False
        try:
            qa.merge_deck(tmp, "general", g["id"], target="discuss")
        except qa.QaError as e:
            gen_merge_fail = "总则" in str(e)
        check("总则卷拒绝并进某本书", gen_merge_fail)
        bad_target = False
        try:
            qa.merge_deck(tmp, "book", did, target="whatever")
        except qa.QaError:
            bad_target = True
        check("非法 target 拒收", bad_target)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def case_context():
    print("\n[6] 上下文：缺什么说什么；总则与本书隔离")
    tmp = make_root()
    try:
        ctx_empty = qa_ai.build_context(tmp, "book")
        for needle in ("没有设定集", "没有整体大纲", "没有书级讨论", "还没有总则问答"):
            check("空书上下文明说读不到：" + needle, needle in ctx_empty, ctx_empty[:120])
        check("空书上下文含批评/驳回账节", "批评账 / 驳回账" in ctx_empty)
        # 种数据
        _json(tmp / "data" / "setting" / "setting.json", {
            "characters": [{"name": "甲", "role": "主角", "traits": {"动机": "找回失物"}}],
            "world": {"locations": [{"name": "旧城"}]},
        })
        (tmp / "data" / "outline" / "chapters").mkdir(parents=True)
        (tmp / "data" / "outline" / "global.md").write_text("# 整体大纲\n起承转合。", encoding="utf-8")
        (tmp / "data" / "outline" / "chapters" / "01.md").write_text("第一章：接任务。", encoding="utf-8")
        _json(tmp / "data" / "spec" / "spec.json", {"brain": {
            "premise": "一个侦探故事", "rules": ["不要超自然"], "voice": ["短句"]}})
        (tmp / "data" / "discuss" / "book").mkdir(parents=True)
        _json(tmp / "data" / "discuss" / "book" / "写什么.json", {
            "chapter": "book", "topic": "写什么", "status": "open", "rounds": 2,
            "constraints": None})
        (tmp / "data" / "discuss" / "book" / "写什么.md").write_text(
            "# 写作讨论：写什么\n\n### 第 2 轮 · 作者\n\n主角现在还没定用谁的眼睛看。", encoding="utf-8")
        # 总则卷 + 答案
        dg, _ = qa.validate_deck_spec(good_deck(1), "general")
        g = qa.save_deck(tmp, "general", dg, mode="step")
        qa.answer(tmp, "general", g["id"], "Q1", kind="pick", k="A", )
        ctx = qa_ai.build_context(tmp, "book")
        for needle in ("甲（主角）", "旧城", "起承转合", "第一章：接任务",
                       "一个侦探故事", "不要超自然", "写什么", "主角现在还没定用谁的眼睛看",
                       "作者总则"):
            check("书本上下文含：" + needle, needle in ctx, ctx[:120])
        gctx = qa_ai.build_context(tmp, "general")
        check("总则上下文：含总则清单", "跨书总则" in gctx)
        check("总则上下文：不泄漏书内设定/大纲",
              "甲（主角）" not in gctx and "一个侦探故事" not in gctx, gctx[:120])
        # 已有问答 digest
        ex = qa_ai.existing_digest(tmp)
        check("已有问答 digest 含题面", "这道题要定的是：Q1 怎么走？" in ex, ex[:160])
        check("已有问答 digest 标明总则", "总则 Q1" in ex, ex[:160])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def case_generate():
    print("\n[7] AI 出题（桩 client）：>6 题 / 缺出处不落盘 / 重复丢弃 / 截断不落盘")
    tmp = make_root()
    try:
        # 好出题：9 题（证明不再 ≤6）
        raw = json.dumps({"title": "第 1 卷", "questions": [
            good_q("Q%d" % i, ask="第 %d 个要定的事是什么？" % i) for i in range(1, 10)
        ]}, ensure_ascii=False)
        stub = StubClient([raw])
        res = qa_ai.generate_deck(tmp, "book", count=9, mode="batch", topic="角色", client=stub)
        did = res["deck"]["id"]
        check("出 9 题并落盘（不再 ≤6）", len(res["deck"]["questions"]) == 9
              and (tmp / "data/qa/decks" / (did + ".json")).is_file(),
              len(res["deck"]["questions"]))
        check("count=9 传给了提示词", stub.calls == 1
              and any("本次请出 9 道题" in str(m.get("content") or "")
                      for m in (stub.last_messages or [])), stub.calls)
        check("生成结果带 usage / model", res.get("usage", {}).get("prompt_tokens") == 100
              and res.get("model") == "fake-model", (res.get("usage"), res.get("model")))
        # 与已有题重复 → 丢弃并报告；仍保留不重复的
        raw2 = json.dumps({"title": "第 2 卷", "questions": [
            good_q("Q1", ask="第 1 个要定的事是什么？"),   # 与已有 Q1 重复
            good_q("Q2", ask="全新的第 2 问？"),
            good_q("Q3", ask="全新的第 2 问？"),            # 卷内重复
            good_q("Q4", ask="全新的第 4 问？"),
        ]}, ensure_ascii=False)
        res2 = qa_ai.generate_deck(tmp, "book", count=4, client=StubClient([raw2]))
        check("重复题被丢弃并列 dropped（已有 1 + 卷内 1）",
              len(res2["deck"]["questions"]) == 2 and len(res2["dropped"]) == 2,
              (len(res2["deck"]["questions"]), res2["dropped"]))
        check("dropped 写明为什么", any("已有问答" in d["why"] for d in res2["dropped"])
              and any("卷内" in d["why"] for d in res2["dropped"]), res2["dropped"])
        # 缺出处 → 不落盘
        bad = good_q("Q1", ask="缺出处的一题？", src="")
        bad_raw = json.dumps({"title": "坏卷", "questions": [bad]}, ensure_ascii=False)
        n_before = len(qa.list_decks(tmp, "book"))
        caught = None
        try:
            qa_ai.generate_deck(tmp, "book", count=1, client=StubClient([bad_raw]))
        except qa_ai.QaAIError as e:
            caught = e
        check("缺出处 → QaAIError(invalid_output) 且提到了出处",
              caught is not None and caught.kind == "invalid_output"
              and any("出处" in x for x in caught.issues), getattr(caught, "issues", None))
        check("缺出处不落盘（卷数不变）", len(qa.list_decks(tmp, "book")) == n_before)
        # 截断 / 空 / 不是 JSON
        for label, reply, kind in (
                ("finish=length 截断", (raw, "length"), "truncated"),
                ("空输出", ("", "stop"), "empty"),
                ("不是 JSON", ("这不是 json", "stop"), "invalid_output")):
            c = None
            try:
                qa_ai.generate_deck(tmp, "book", count=1, client=StubClient([reply]))
            except qa_ai.QaAIError as e:
                c = e
            check("拒收并说明：" + label, c is not None and c.kind == kind,
                  getattr(c, "kind", None))
        check("失败都不落盘（卷数不变）", len(qa.list_decks(tmp, "book")) == n_before)
        # 总则出题落 data/preferences
        gen_raw = json.dumps({"title": "总则第 1 卷",
                              "questions": [good_q("Q1", ask="通用偏好：文风选哪种？")]},
                             ensure_ascii=False)
        rg = qa_ai.generate_deck(tmp, "general", count=1, mode="step",
                                 client=StubClient([gen_raw]))
        check("总则出题落 data/preferences/decks/",
              (tmp / "data/preferences/decks" / (rg["deck"]["id"] + ".json")).is_file())
        # 无 client / self 语义
        c2 = None
        try:
            qa_ai.generate_deck(tmp, "book", count=1, client=None)
        except qa_ai.QaAIError as e:
            c2 = e
        check("没有可用 client → 明确说 self 不调模型",
              c2 is not None and "self" in str(c2), str(c2))
        # 不读不写方寸（源码自查）
        for fn in ("qa.py", "qa_ai.py"):
            src = (ROOT / "scripts" / "utils" / fn).read_text(encoding="utf-8")
            # 注释里提到“方寸”可以；代码里不许有 task-data/fangcun 路径/调用
            code = re.sub(r'"""[\s\S]*?"""', "", src)
            code = re.sub(r"#.*", "", code)
            check("%s 代码里没有 fangcun/task-data 读写" % fn,
                  ("fangcun" not in code and "task-data" not in code), fn)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def case_repose():
    print("\n[8] 重摆一题（再摆几个 / 撕题反问后重出）：旧版归档到 variants")
    tmp = make_root()
    try:
        d, _ = qa.validate_deck_spec(good_deck(2), "book")
        saved = qa.save_deck(tmp, "book", d, mode="step")
        did = saved["id"]
        new_q = {"question": {
            "ask": "重摆版：这条线要怎么收？",
            "now": "（重摆版）现状",
            "options": [opt("A", "收得紧"), opt("B", "收得松")],
            "opinion": "A：第 2 章的 3 条线索都指向紧收（data/outline/global.md）",
            "notAnswer": "不答：旧选项硬写",
            "line": "选 A 后出现松收的结构即违约",
            "src": "大纲·第 2 章（data/outline/global.md）",
            "nav": "结构",
        }}
        stub = StubClient([json.dumps(new_q, ensure_ascii=False)])
        res = qa_ai.repose_question(tmp, "book", did, "Q1", tip="选项太难选了", client=stub)
        q = res["question"]
        check("variant=2 且 variants 存旧版",
              res["variant"] == 2 and len(q["variants"]) == 1
              and q["variants"][0]["ask"] == "这道题要定的是：Q1 怎么走？", q.get("variants"))
        check("题面已换成新一版（ask/options/nav）",
              q["ask"] == "重摆版：这条线要怎么收？"
              and [o["t"] for o in q["options"]] == ["收得紧", "收得松"]
              and q["nav"] == "结构", q.get("ask"))
        rd = qa.read_deck(tmp, "book", did)
        check("落盘后读得到新版（variant_count=2）",
              rd["deck"]["questions"][0]["variant_count"] == 2, rd["deck"]["questions"][0].keys())
        check("重摆提示词带上了理由", any("选项太难选了" in str(m.get("content") or "")
              for m in (stub.last_messages or [])), stub.calls)
        # 重摆输出不合规（缺 src） → 不写盘
        bad = {"question": {**new_q["question"], "src": "", "ask": "新问题？"}}
        bad_raise = False
        before = qa.read_deck(tmp, "book", did)["deck"]["questions"][0]["ask"]
        try:
            qa_ai.repose_question(tmp, "book", did, "Q1",
                                  client=StubClient([json.dumps(bad, ensure_ascii=False)]))
        except qa_ai.QaAIError as e:
            bad_raise = e.kind == "invalid_output"
        after = qa.read_deck(tmp, "book", did)["deck"]["questions"][0]["ask"]
        check("重摆不合规 → 拒且 deck 不变", bad_raise and before == after, (bad_raise, before, after))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    print("=" * 66)
    print("写作讨论问答 P0-A（数据层 + AI 出题 + 六态 + 并进）")
    print("=" * 66)
    for fn in (case_validate, case_scope_and_save, case_switch_items, case_six_states,
               case_merge, case_context, case_generate, case_repose):
        fn()
    print("-" * 66)
    print("通过 %d / 失败 %d" % (len(PASS), len(FAIL)))
    if FAIL:
        print("未通过：" + "、".join(FAIL))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
