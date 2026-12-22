# -*- coding: utf-8 -*-
"""批评账接入（2026-12-22，问卷 critique-ledger-20261222 S1=B / S2=A）单测。

覆盖：作者签字后门、doctor 不变量、迁移双向、书过滤、四账去重/冲突/预算、
三个注入入口与换书归档接线。
"""
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from utils import critique_map as CM                     # noqa: E402
from utils import discussion                             # noqa: E402
from utils import dislike_ledger as DL                   # noqa: E402
from utils import ledger_merge as LM                     # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="nf_crit_integ_"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


class TestSignAndDoctor(Base):
    def _rejected(self, text, book="", issue=None):
        iss = issue or CM.say(self.tmp, "问题：" + text, scope="book", book=book)
        p = CM.propose(self.tmp, iss["id"], text, by="ai")
        return iss, p

    def test_decide_requires_author_and_blocks_superseded(self):
        iss = CM.say(self.tmp, "测试问题", scope="book")
        p = CM.propose(self.tmp, iss["id"], "测试写法")
        for st in ("open", "accepted", "rejected"):
            with self.assertRaises(ValueError):
                CM.decide(self.tmp, p["id"], st)
        with self.assertRaises(ValueError):
            CM.decide(self.tmp, p["id"], "accepted", by="ai")
        with self.assertRaises(ValueError):
            CM.decide(self.tmp, p["id"], "superseded", by="author")
        CM.decide(self.tmp, p["id"], "accepted", by="author")
        nodes, _ = CM.load(self.tmp)
        self.assertEqual(nodes[p["id"]]["status"], "accepted")
        self.assertTrue(CM.doctor(self.tmp)["ok"])

    def test_doctor_catches_one_sided_supersede_and_ai_signature(self):
        iss = CM.say(self.tmp, "测试问题", scope="book")
        p = CM.propose(self.tmp, iss["id"], "测试写法")
        pfile = self.tmp / "data" / "critique" / "nodes.jsonl"
        with pfile.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"id": "e-one-sided", "type": "status",
                                "target": p["id"], "status": "superseded",
                                "by": "author"}, ensure_ascii=False) + "\n")
        d = CM.doctor(self.tmp)
        kinds = [x["kind"] for x in d["problems"]]
        self.assertIn("单向取代", kinds, d["problems"])
        with pfile.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"id": "e-ai-sign", "type": "status",
                                "target": p["id"], "status": "open",
                                "by": "ai"}, ensure_ascii=False) + "\n")
        kinds = [x["kind"] for x in CM.doctor(self.tmp)["problems"]]
        self.assertIn("变更缺作者签字", kinds)

    def test_supersede_bidirectional_ok(self):
        iss = CM.say(self.tmp, "取代问题", scope="book")
        a = CM.propose(self.tmp, iss["id"], "旧写法")
        b = CM.propose(self.tmp, iss["id"], "新写法")
        CM.decide(self.tmp, a["id"], "accepted", by="author")
        CM.supersede(self.tmp, a["id"], b["id"], by="author")
        nodes, _ = CM.load(self.tmp)
        self.assertIn(b["id"], nodes[a["id"]].get("superseded_by") or [])
        self.assertIn(a["id"], nodes[b["id"]].get("supersedes") or [])
        self.assertTrue(CM.doctor(self.tmp)["ok"])

    def test_migration_links_are_bidirectional(self):
        p = self.tmp / "data" / "critique" / "spiral.jsonl"
        p.parent.mkdir(parents=True)
        rows = [
            {"target": "规则甲", "target_key": "规则", "critique": "不成立",
             "level": "root", "survives": "旧幸存命题", "at": "2026-12-12T22:00:00"},
            {"target": "规则乙", "target_key": "规则", "critique": "仍不成立",
             "level": "root", "overturns": "旧幸存命题",
             "survives": "新幸存命题", "at": "2026-12-12T22:01:00"},
        ]
        p.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n",
                     encoding="utf-8")
        r = CM.migrate_legacy(self.tmp, dry_run=False)
        self.assertEqual(r["unmatched_overturns"], [])
        nodes, _ = CM.load(self.tmp)
        old = next(n for n in nodes.values()
                   if n.get("type") == "position" and n.get("text") == "旧幸存命题")
        new = next(n for n in nodes.values()
                   if n.get("type") == "position" and n.get("text") == "新幸存命题")
        self.assertEqual(old.get("status"), "superseded")
        self.assertEqual(old.get("superseded_by"), [new["id"]])
        self.assertEqual(new.get("supersedes"), [old["id"]])
        self.assertTrue(CM.doctor(self.tmp)["ok"], CM.doctor(self.tmp)["problems"])


class TestPromptAndMerge(Base):
    def _reject(self, text, book="", issue=None):
        iss = issue or CM.say(self.tmp, "问题：" + text, scope="book", book=book)
        p = CM.propose(self.tmp, iss["id"], text, by="ai")
        CM.decide(self.tmp, p["id"], "rejected", by="author")
        return iss, p

    def test_for_prompt_book_filter_and_hard_budget(self):
        self._reject("甲书写法", book="甲书")
        self._reject("乙书写法", book="乙书")
        self._reject("空书写法", book="")
        out = CM.for_prompt(self.tmp, max_chars=400, book="甲书")
        self.assertIn("甲书写法", out)
        self.assertIn("空书写法", out, "anchor.book 为空的旧数据按当前书处理")
        self.assertNotIn("乙书写法", out)
        self.assertLessEqual(len(out), 400)
        texts = [e["text"] for e in CM.prompt_entries(self.tmp, book="甲书")]
        self.assertIn("甲书写法", texts)
        self.assertNotIn("乙书写法", texts)

        for i in range(30):
            self._reject("把这条也否掉%02d" % i, book="甲书")
        short = CM.for_prompt(self.tmp, max_chars=300, book="甲书")
        self.assertLessEqual(len(short), 300)
        self.assertIn("没放进来", short)

    def test_ledger_merge_dedupes_conflicts_and_canon(self):
        discussion.open_thread(1, "讨论话题", root=self.tmp)
        discussion.decide(1, "讨论话题", must=["主角必须开信"],
                          must_not=["出现旁白解说"], root=self.tmp)
        iss = CM.say(self.tmp, "结尾怎么收", scope="chapter", chapter=1)
        p_acc = CM.propose(self.tmp, iss["id"], "主角必须开信", by="ai")
        CM.decide(self.tmp, p_acc["id"], "accepted", by="author")
        p_rej = CM.propose(self.tmp, iss["id"], "出现旁白解说", by="ai")
        CM.decide(self.tmp, p_rej["id"], "rejected", by="author")

        p4 = CM.propose(self.tmp, iss["id"], "结尾再点题", by="ai")
        CM.argue(self.tmp, p4["id"], "在替读者算账", stance="con", by="ai")
        CM.decide(self.tmp, p4["id"], "rejected", by="author")

        # 同一说法同时有已定与已否 → 必须显式冲突，不能静默留一条
        c_acc = CM.propose(self.tmp, iss["id"], "同一说法", by="ai")
        CM.decide(self.tmp, c_acc["id"], "accepted", by="author")
        c_rej = CM.propose(self.tmp, iss["id"], "同一说法", by="ai")
        CM.decide(self.tmp, c_rej["id"], "rejected", by="author")

        # 驳回账里重复一条（同 claim）和新增一条
        DL.record(self.tmp, "suggestion", "结尾再点题", "已经在批评账里")
        DL.record(self.tmp, "text", "别用比喻", "像AI腔")

        # 另一条只和 canon 撞（≥8 字，防止短词误判重复）
        iss2 = CM.say(self.tmp, "别写巧合", scope="book")
        p_c = CM.propose(self.tmp, iss2["id"], "禁止在关键场景写巧合", by="ai")
        CM.decide(self.tmp, p_c["id"], "rejected", by="author")

        block = LM.build_block(self.tmp, 1, book="", max_chars=4000,
                               canon_text="### 已定决策\n- 禁止在关键场景写巧合\n")
        for text in ("主角必须开信", "出现旁白解说", "结尾再点题", "别用比喻"):
            self.assertEqual(block.count(text), 1, (text, block))
        self.assertIn("在替读者算账", block)
        self.assertIn("冲突", block)
        self.assertIn("同一说法", block)
        self.assertIn("与已定决策冲突", block)
        self.assertNotIn("全部都正常", block)

    def test_ledger_merge_budget_is_hard(self):
        iss = CM.say(self.tmp, "很多条", scope="book")
        for i in range(40):
            p = CM.propose(self.tmp, iss["id"], "被否的长写法%02d" % i, by="ai")
            CM.decide(self.tmp, p["id"], "rejected", by="author")
        short = LM.build_block(self.tmp, 1, book="", max_chars=300)
        self.assertLessEqual(len(short), 300)
        self.assertIn("没列进来", short)

    def test_ledger_merge_empty_sources_returns_empty(self):
        self.assertEqual(LM.build_block(self.tmp, 1, book=""), "")


class TestWiring(Base):
    def test_switch_book_archives_three_ledgers(self):
        import switch_book as sb
        for name in ("critique", "rejects", "discuss"):
            self.assertIn(name, sb.ITEMS)

    def test_injection_points_wired(self):
        s4 = (ROOT / "scripts" / "stage4_writing.py").read_text(encoding="utf-8")
        enh = (ROOT / "scripts" / "utils" / "enhanced_chapter.py").read_text(
            encoding="utf-8")
        brief = (ROOT / "scripts" / "utils" / "discuss_brief.py").read_text(
            encoding="utf-8")
        self.assertIn("from utils import ledger_merge", s4)
        self.assertIn('"discussion_block": discussion_block', s4)
        self.assertIn("ledger_merge", enh)
        self.assertIn("ledger_merge", brief)

    def test_api_route_and_guard_wired(self):
        from utils import agent_guard
        import nf_api_domains.critique as dom
        routes = {(m, p) for m, p, _fn in dom.ROUTES}
        for path in ("/critique/map", "/critique/prompt", "/critique/issue",
                     "/critique/position", "/critique/argument",
                     "/critique/decide", "/critique/supersede"):
            self.assertTrue(any(p == path for _m, p in routes), path)
        for path in ("/critique/issue", "/critique/decide", "/critique/supersede"):
            self.assertIn(path, agent_guard.FORBIDDEN_IN_AGENT_MODE)
        api_src = (ROOT / "scripts" / "nf_api.py").read_text(encoding="utf-8")
        for path in ("/critique/map", "/critique/decide", "/critique/issue"):
            self.assertIn(path, api_src)


if __name__ == "__main__":
    unittest.main()
