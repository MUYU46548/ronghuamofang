# -*- coding: utf-8 -*-
"""critique_map 单测：IBIS 结构规则 + ADR 生命周期 + 作者签字。

跑法：.venv/Scripts/python.exe -m unittest tests.unit.test_critique_map -v
"""
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from utils import critique_map as M  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="cmap_"))

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def issue(self, text="这章结尾该怎么收", **kw):
        return M.say(self.tmp, text, **kw)

    def pos(self, issue_id, text="删掉点题段", **kw):
        return M.propose(self.tmp, issue_id, text, **kw)


class TestIbisRules(Base):
    def test_say_creates_issue(self):
        e = self.issue()
        self.assertEqual(e["type"], "issue")
        self.assertEqual(e["status"], "open")
        self.assertEqual(M.stats(self.tmp)["total"], 1)

    def test_empty_text_rejected(self):
        with self.assertRaises(ValueError):
            M.say(self.tmp, "  ")

    def test_term_scope_needs_term_and_chapter(self):
        with self.assertRaises(ValueError):
            M.say(self.tmp, "这个词不对", scope="term", chapter=1)
        with self.assertRaises(ValueError):
            M.say(self.tmp, "这个词不对", scope="term", term="踩镲")

    def test_parent_must_be_issue(self):
        with self.assertRaises(ValueError):
            self.issue(parent="不存在")
        iss = self.issue()
        p = self.pos(iss["id"])
        with self.assertRaises(ValueError):
            M.say(self.tmp, "子问题", parent=p["id"])

    def test_argument_only_on_position(self):
        iss = self.issue()
        with self.assertRaises(ValueError):
            M.argue(self.tmp, iss["id"], "因为不对")

    def test_propose_needs_existing_issue(self):
        with self.assertRaises(ValueError):
            M.propose(self.tmp, "nope", "某个写法")


class TestAdrLifecycle(Base):
    def test_signing_requires_author(self):
        iss = self.issue()
        p = self.pos(iss["id"])
        with self.assertRaises(ValueError):
            M.decide(self.tmp, p["id"], "accepted", by="ai")
        M.decide(self.tmp, p["id"], "accepted", by="author")
        self.assertEqual(len(M.settled(self.tmp)), 1)

    def test_status_replay_keeps_history(self):
        """节点行不改写，状态由事件重放 —— 旧记录仍是原样。"""
        iss = self.issue()
        p = self.pos(iss["id"])
        M.decide(self.tmp, p["id"], "accepted", by="author")
        M.decide(self.tmp, p["id"], "rejected", by="author", note="改主意了")
        nodes, _ = M.load(self.tmp)
        self.assertEqual(nodes[p["id"]]["status"], "rejected")
        self.assertEqual(nodes[p["id"]]["text"], "删掉点题段")
        self.assertEqual(M.settled(self.tmp), [])

    def test_supersede_is_bidirectional(self):
        iss = self.issue()
        old = self.pos(iss["id"], "AI 那版结尾")
        new = self.pos(iss["id"], "只留物象那版")
        M.decide(self.tmp, old["id"], "accepted", by="author")
        M.decide(self.tmp, new["id"], "accepted", by="author")
        M.supersede(self.tmp, old["id"], new["id"])
        nodes, _ = M.load(self.tmp)
        self.assertEqual(nodes[old["id"]]["status"], "superseded")
        self.assertEqual(nodes[old["id"]]["superseded_by"], [new["id"]])
        self.assertEqual(nodes[new["id"]]["supersedes"], [old["id"]])
        self.assertEqual([p["id"] for p in M.settled(self.tmp)], [new["id"]])

    def test_supersede_cross_issue_rejected(self):
        a = self.issue("问题一")
        b = self.issue("问题二")
        pa = self.pos(a["id"])
        pb = self.pos(b["id"], "另一条")
        with self.assertRaises(ValueError):
            M.supersede(self.tmp, pa["id"], pb["id"])

    def test_supersede_requires_author(self):
        iss = self.issue()
        old = self.pos(iss["id"], "旧")
        new = self.pos(iss["id"], "新")
        with self.assertRaises(ValueError):
            M.supersede(self.tmp, old["id"], new["id"], by="ai")

    def test_amend_marks_partial(self):
        iss = self.issue()
        old = self.pos(iss["id"], "原判断")
        new = self.pos(iss["id"], "修订判断")
        M.decide(self.tmp, old["id"], "accepted", by="author")
        M.amend(self.tmp, old["id"], new["id"])
        nodes, _ = M.load(self.tmp)
        self.assertEqual(nodes[old["id"]]["status"], "amended")
        self.assertEqual(nodes[old["id"]]["amended_by"], [new["id"]])

    def test_settle_issue_requires_author(self):
        iss = self.issue()
        with self.assertRaises(ValueError):
            M.settle_issue(self.tmp, iss["id"], by="ai")
        M.settle_issue(self.tmp, iss["id"], by="author")
        self.assertEqual(M.open_issues(self.tmp), [])

    def test_reopen_brings_issue_back(self):
        iss = self.issue()
        M.settle_issue(self.tmp, iss["id"], by="author")
        with self.assertRaises(ValueError):
            M.reopen(self.tmp, iss["id"], by="ai")
        M.reopen(self.tmp, iss["id"], by="author", reason="作者改主意了")
        self.assertEqual([x["id"] for x in M.open_issues(self.tmp)], [iss["id"]])
        nodes, _ = M.load(self.tmp)
        self.assertEqual(nodes[iss["id"]]["status"], "open")


class TestRealBooks(Base):
    def _book(self, name, text):
        d = self.tmp / "data" / "books" / name / "chapters" / "raw"
        d.mkdir(parents=True)
        (d / "01.md").write_text(text, encoding="utf-8")

    def test_list_chapters(self):
        self._book("甲书", "第一章正文")
        self._book("乙书", "第一章正文")
        rows = M.list_chapters(self.tmp)
        self.assertEqual([(r["book"], r["chapter"]) for r in rows],
                         [("乙书", 1), ("甲书", 1)] if "乙书" < "甲书" else [("甲书", 1), ("乙书", 1)])

    def test_verify_scoped_by_book(self):
        """同一句只在甲书里，乙书的锚点必须报漂移 —— 不能跨书误判。"""
        self._book("甲书", "盐埕的船靠岸时，风先从跳板上过来。")
        self._book("乙书", "别的开头，完全两样。")
        i1 = M.say(self.tmp, "开篇语感", scope="chapter", chapter=1, book="甲书",
                   quote="盐埕的船靠岸时，风先从跳板上过来。")
        M.propose(self.tmp, i1["id"], "保留原句")
        i2 = M.say(self.tmp, "开篇语感", scope="chapter", chapter=1, book="乙书",
                   quote="盐埕的船靠岸时，风先从跳板上过来。")
        M.propose(self.tmp, i2["id"], "保留原句")
        r = M.verify_anchors(self.tmp, books_dir=self.tmp / "data" / "books")
        by_book = {x["book"]: x["state"] for x in r["rows"]}
        self.assertEqual(by_book["甲书"], "ok")
        self.assertEqual(by_book["乙书"], "missing")

    def test_book_lands_in_anchor(self):
        e = M.say(self.tmp, "某处", scope="chapter", chapter=3, book="雾港核心")
        self.assertEqual(e["anchor"]["book"], "雾港核心")
        self.assertEqual(e["anchor"]["chapter"], 3)


class TestDocxCorpus(Base):
    def test_docx_text_and_verify(self):
        import zipfile
        d = self.tmp / "texts"
        d.mkdir(parents=True)
        docx = d / "书稿.docx"
        with zipfile.ZipFile(str(docx), "w") as z:
            z.writestr("word/document.xml",
                       "<w:document><w:body><w:p><w:r><w:t>盐埕的船靠岸时，风先从跳板上过来。</w:t>"
                       "</w:r></w:p><w:p><w:r><w:t>第二段。</w:t></w:r></w:p></w:body></w:document>")
        iss = M.say(self.tmp, "开篇语感", scope="chapter", chapter=1,
                    quote="盐埕的船靠岸时，风先从跳板上过来。")
        M.propose(self.tmp, iss["id"], "保留原句")
        r = M.verify_anchors(self.tmp, texts_dir=d)
        self.assertEqual(r["corpus_files"], 1)
        self.assertEqual(r["ok"], 1, "docx 里的句子必须能命中")

    def test_docx_broken_file_is_skipped(self):
        d = self.tmp / "texts"
        d.mkdir(parents=True)
        (d / "坏.docx").write_bytes(b"not a zip")
        iss = M.say(self.tmp, "某处", scope="chapter", chapter=1, quote="随便一句")
        M.propose(self.tmp, iss["id"], "某写法")
        r = M.verify_anchors(self.tmp, texts_dir=d)
        self.assertEqual(r["corpus_files"], 0, "坏 docx 不能把校验弄崩")
        self.assertEqual(len(r["missing"]), 1)


class TestUndoHistory(Base):
    def test_history_lists_recent_and_skips_undone(self):
        i1 = self.issue("第一个")
        self.pos(i1["id"], "写法甲")
        rows = M.undo_history(self.tmp)
        self.assertEqual(len(rows), 2)
        self.assertIn("写法", rows[0]["label"])
        M.undo(self.tmp)
        rows2 = M.undo_history(self.tmp)
        self.assertEqual(len(rows2), 1, "撤销过的不该再出现在可撤销里")

    def test_history_empty(self):
        self.assertEqual(M.undo_history(self.tmp), [])


class TestUndo(Base):
    def test_undo_retracts_new_issue(self):
        iss = self.issue()
        M.undo(self.tmp)
        self.assertEqual(M.tree(self.tmp), [], "撤回后视图里不该再有它")
        nodes, _ = M.load(self.tmp)
        self.assertEqual(nodes, {}, "节点从视图消失")

    def test_undo_restores_status(self):
        iss = self.issue()
        p = self.pos(iss["id"])
        M.decide(self.tmp, p["id"], "accepted", by="author")
        self.assertEqual(len(M.settled(self.tmp)), 1)
        M.undo(self.tmp)
        nodes, _ = M.load(self.tmp)
        self.assertEqual(nodes[p["id"]]["status"], "open")

    def test_undo_supersede_restores_both_sides(self):
        iss = self.issue()
        old = self.pos(iss["id"], "旧写法")
        new = self.pos(iss["id"], "新写法")
        M.decide(self.tmp, old["id"], "accepted", by="author")
        M.supersede(self.tmp, old["id"], new["id"])
        M.undo(self.tmp)
        nodes, _ = M.load(self.tmp)
        self.assertEqual(nodes[old["id"]]["status"], "accepted", "旧的要恢复成现行")
        self.assertEqual(nodes[new["id"]]["status"], "open")
        self.assertNotIn("superseded_by", nodes[old["id"]])
        self.assertNotIn("supersedes", nodes[new["id"]])

    def test_undo_supersede_without_gid(self):
        """旧数据没写 gid，撤销也必须把一对都回滚，不能留半截。"""
        iss = self.issue()
        old = self.pos(iss["id"], "旧")
        new = self.pos(iss["id"], "新")
        M.decide(self.tmp, old["id"], "accepted", by="author")
        p = self.tmp / "data" / "critique" / "nodes.jsonl"
        rows = [
            {"id": "e-old", "type": "status", "target": old["id"],
             "status": "superseded", "superseded_by": [new["id"]], "by": "author",
             "at": "2026-12-12T23:00:00"},
            {"id": "e-new", "type": "status", "target": new["id"],
             "supersedes": [old["id"]], "by": "author", "at": "2026-12-12T23:00:00"},
        ]
        with p.open("a", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        nodes, _ = M.load(self.tmp)
        self.assertEqual(nodes[old["id"]]["status"], "superseded")
        M.undo(self.tmp)
        nodes, _ = M.load(self.tmp)
        self.assertEqual(nodes[old["id"]]["status"], "accepted", "旧的要回滚")
        self.assertEqual(nodes[new["id"]]["status"], "open")
        self.assertNotIn("superseded_by", nodes[old["id"]])

    def test_undo_requires_author(self):
        self.issue()
        with self.assertRaises(ValueError):
            M.undo(self.tmp, by="ai")

    def test_undo_empty_raises(self):
        with self.assertRaises(ValueError):
            M.undo(self.tmp)


class TestRequote(Base):
    def test_requote_replaces_anchor(self):
        iss = M.say(self.tmp, "某处", scope="chapter", chapter=1, quote="旧的原句")
        p = M.propose(self.tmp, iss["id"], "某写法", quote="旧的原句")
        M.requote(self.tmp, p["id"], "新的原句", chapter=2)
        nodes, _ = M.load(self.tmp)
        self.assertEqual(nodes[p["id"]]["anchor"]["quote"], "新的原句")
        self.assertEqual(nodes[p["id"]]["anchor"]["chapter"], 2)

    def test_requote_requires_author_and_text(self):
        iss = M.say(self.tmp, "某处", scope="chapter", chapter=1)
        p = M.propose(self.tmp, iss["id"], "某写法")
        with self.assertRaises(ValueError):
            M.requote(self.tmp, p["id"], "新句", by="ai")
        with self.assertRaises(ValueError):
            M.requote(self.tmp, p["id"], "   ")

    def test_prompt_only_open(self):
        iss = self.issue("还没解决的问题")
        p = self.pos(iss["id"], "被否掉的写法")
        M.decide(self.tmp, p["id"], "rejected", by="author")
        full = M.for_prompt(self.tmp, 4000)
        only = M.for_prompt(self.tmp, 4000, only_open=True)
        self.assertIn("被否掉的写法", full)
        self.assertNotIn("被否掉的写法", only)
        self.assertIn("还没解决的问题", only)


class TestArchive(Base):
    def test_archive_hides_from_tree_keeps_data(self):
        iss = self.issue("要收起来的问题")
        self.pos(iss["id"], "某写法")
        M.settle_issue(self.tmp, iss["id"], by="author")
        M.archive(self.tmp, iss["id"])
        self.assertEqual(M.tree(self.tmp), [], "归档后列表里看不到")
        self.assertEqual(len(M.tree(self.tmp, include_archived=True)), 1, "账还在")
        self.assertEqual(M.stats(self.tmp)["total"], 2, "节点没被删（1 问题 + 1 写法）")

    def test_archive_plan_lists_old_settled(self):
        iss = self.issue("很早以前结的")
        M.settle_issue(self.tmp, iss["id"], by="author")
        rows = M.archive_plan(self.tmp, idle_days=0)
        self.assertEqual([r["issue"] for r in rows], [iss["id"]])
        rows2 = M.archive_plan(self.tmp, idle_days=3650)
        self.assertEqual(rows2, [], "没到期的不该进来")

    def test_archive_requires_author(self):
        iss = self.issue()
        with self.assertRaises(ValueError):
            M.archive(self.tmp, iss["id"], by="ai")

    def test_prompt_distinguishes_superseded(self):
        iss = self.issue()
        v1 = self.pos(iss["id"], "旧版本写法")
        v2 = M.revise(self.tmp, v1["id"], "新版本写法")
        M.decide(self.tmp, v2["id"], "accepted", by="author")
        block = M.for_prompt(self.tmp, 4000)
        self.assertIn("已被取代", block, "取代的不该混进'已否'")
        self.assertNotIn("[已否] 旧版本写法", block)

    def test_prompt_puts_recent_rejections_first(self):
        for i in range(3):
            iss = self.issue("问题%d" % i)
            p = self.pos(iss["id"], "写法%d" % i)
            M.decide(self.tmp, p["id"], "rejected", by="author")
        block = M.for_prompt(self.tmp, max_chars=8000)
        self.assertLess(block.index("写法2"), block.index("写法0"),
                        "最近被否的应排在前面")


class TestRepair(Base):
    def _orphan(self):
        p = self.tmp / "data" / "critique" / "nodes.jsonl"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"id": "n-orphan", "type": "position", "text": "挂空的写法",
                                 "issue": "n-gone", "status": "open",
                                 "anchor": {"book": "甲书", "chapter": 2}},
                                ensure_ascii=False) + "\n", encoding="utf-8")

    def test_repair_offers_candidates(self):
        self._orphan()
        iid = M.say(self.tmp, "同书同章的问题", scope="chapter", chapter=2, book="甲书")["id"]
        r = M.repair_options(self.tmp)
        self.assertFalse(r["ok"])
        item = r["problems"][0]
        self.assertEqual(item["kind"], "孤儿写法")
        self.assertIn(iid, [o["issue"] for o in item["options"]])

    def test_reattach_fixes_orphan(self):
        self._orphan()
        iid = M.say(self.tmp, "目标问题", scope="chapter", chapter=2, book="甲书")["id"]
        M.reattach(self.tmp, "n-orphan", iid)
        r = M.doctor(self.tmp)
        self.assertTrue(r["ok"], r["problems"])
        nodes, _ = M.load(self.tmp)
        self.assertEqual(nodes["n-orphan"]["issue"], iid)

    def test_resolve_double_keeps_one(self):
        iss = self.issue()
        a = self.pos(iss["id"], "甲")
        b = self.pos(iss["id"], "乙")
        p = self.tmp / "data" / "critique" / "nodes.jsonl"
        with p.open("a", encoding="utf-8") as f:
            for pid in (a["id"], b["id"]):
                f.write(json.dumps({"id": "e-" + pid, "type": "status", "target": pid,
                                    "status": "accepted", "by": "author"},
                                   ensure_ascii=False) + "\n")
        r = M.resolve_double(self.tmp, iss["id"], b["id"])
        self.assertEqual(r["superseded"], [a["id"]])
        self.assertEqual([x["id"] for x in M.settled(self.tmp)], [b["id"]])
        self.assertTrue(M.doctor(self.tmp)["ok"])

    def test_reattach_requires_author(self):
        self._orphan()
        iid = M.say(self.tmp, "目标问题")["id"]
        with self.assertRaises(ValueError):
            M.reattach(self.tmp, "n-orphan", iid, by="ai")


class TestExport(Base):
    def test_export_marks_anchor_state(self):
        iss = M.say(self.tmp, "某处", scope="chapter", chapter=1, quote="原句")
        p = M.propose(self.tmp, iss["id"], "写法甲", quote="原句")
        text = M.export_markdown(self.tmp, {p["id"]: "missing"})
        self.assertIn("锚点：已漂", text)
        text2 = M.export_markdown(self.tmp, {p["id"]: "ok"})
        self.assertIn("锚点：仍在", text2)

    def test_export_without_verify_has_no_mark(self):
        iss = M.say(self.tmp, "某处", scope="chapter", chapter=1, quote="原句")
        M.propose(self.tmp, iss["id"], "写法甲", quote="原句")
        self.assertNotIn("锚点：", M.export_markdown(self.tmp))


class TestRevise(Base):
    def test_revise_creates_version_chain(self):
        iss = self.issue()
        v1 = self.pos(iss["id"], "第一版")
        M.decide(self.tmp, v1["id"], "accepted", by="author")
        v2 = M.revise(self.tmp, v1["id"], "第二版")
        nodes, _ = M.load(self.tmp)
        self.assertEqual(nodes[v1["id"]]["status"], "superseded")
        self.assertEqual(nodes[v1["id"]]["superseded_by"], [v2["id"]])
        self.assertEqual(nodes[v2["id"]]["status"], "open", "改写不等于自动拍板")
        chain = M.versions(self.tmp, v2["id"])
        self.assertEqual([x["text"] for x in chain], ["第一版", "第二版"])

    def test_tree_carries_version_count(self):
        iss = self.issue()
        v1 = self.pos(iss["id"], "第一版")
        v2 = M.revise(self.tmp, v1["id"], "第二版")
        M.revise(self.tmp, v2["id"], "第三版")
        ver = {p["id"]: p["version"] for p in M.tree(self.tmp)[0]["positions"]}
        self.assertEqual(ver[v1["id"]], 1)
        self.assertEqual(ver[v2["id"]], 2)

    def test_versions_of_unrevised(self):
        iss = self.issue()
        v = self.pos(iss["id"], "只有一版")
        self.assertEqual([x["text"] for x in M.versions(self.tmp, v["id"])], ["只有一版"])

    def test_revise_requires_author(self):
        iss = self.issue()
        v = self.pos(iss["id"], "原版")
        with self.assertRaises(ValueError):
            M.revise(self.tmp, v["id"], "新版", by="ai")

    def test_settle_many_skips_settled(self):
        a = self.issue("甲")
        b = self.issue("乙")
        M.settle_issue(self.tmp, a["id"], by="author")
        r = M.settle_many(self.tmp, [a["id"], b["id"]])
        self.assertEqual(r["settled"], 1, "已结案的不重复结")
        self.assertEqual(M.open_issues(self.tmp), [])


class TestTimeline(Base):
    def test_timeline_orders_and_labels(self):
        iss = self.issue("第一个问题")
        p = self.pos(iss["id"], "第一条写法")
        M.argue(self.tmp, p["id"], "这条不行", stance="con")
        M.decide(self.tmp, p["id"], "rejected", by="author")
        rows = M.timeline(self.tmp)
        labels = [r["label"] for r in rows]
        self.assertEqual(labels[0], "记问题")
        self.assertIn("提写法", labels)
        self.assertIn("写论证", labels)
        self.assertIn("改成 已否", labels)
        # 每个动作都能指回问题
        self.assertTrue(all(r["issue"] for r in rows if r["type"] != "argument"))

    def test_timeline_skips_undone(self):
        self.issue("会被撤掉")
        n = len(M.timeline(self.tmp))
        M.undo(self.tmp)
        self.assertEqual(len(M.timeline(self.tmp)), n - 1, "撤回的不该出现在否定史里")

    def test_timeline_hides_undone_supersede(self):
        iss = self.issue()
        a = self.pos(iss["id"], "旧写法")
        b = self.pos(iss["id"], "新写法")
        M.decide(self.tmp, a["id"], "accepted", by="author")
        M.supersede(self.tmp, a["id"], b["id"])
        self.assertIn("取代", [r["label"] for r in M.timeline(self.tmp)])
        M.undo(self.tmp)
        self.assertNotIn("取代", [r["label"] for r in M.timeline(self.tmp)],
                         "撤掉的取代不该留在否定史里")

    def test_prompt_budget(self):
        for i in range(40):
            iss = self.issue("问题%d" % i)
            p = self.pos(iss["id"], "写法%d" % i)
            M.decide(self.tmp, p["id"], "rejected", by="author")
        short = M.for_prompt(self.tmp, max_chars=300)
        long = M.for_prompt(self.tmp, max_chars=3000)
        self.assertLess(len(short), len(long))
        self.assertIn("没放进来", short)


class TestDoctor(Base):
    def test_clean_ledger(self):
        iss = self.issue()
        self.pos(iss["id"])
        r = M.doctor(self.tmp)
        self.assertTrue(r["ok"], r["problems"])

    def test_orphan_position_detected(self):
        p = self.tmp / "data" / "critique" / "nodes.jsonl"
        p.parent.mkdir(parents=True)
        p.write_text(json.dumps({"id": "n1", "type": "position", "text": "孤儿",
                                 "issue": "不存在", "status": "open"},
                                ensure_ascii=False) + "\n", encoding="utf-8")
        r = M.doctor(self.tmp)
        self.assertFalse(r["ok"])
        self.assertEqual(r["problems"][0]["kind"], "孤儿写法")

    def test_double_current_detected(self):
        iss = self.issue()
        a = self.pos(iss["id"], "甲")
        b = self.pos(iss["id"], "乙")
        p = self.tmp / "data" / "critique" / "nodes.jsonl"
        with p.open("a", encoding="utf-8") as f:
            for pid in (a["id"], b["id"]):
                f.write(json.dumps({"id": "e-" + pid, "type": "status", "target": pid,
                                    "status": "accepted", "by": "author"},
                                   ensure_ascii=False) + "\n")
        r = M.doctor(self.tmp)
        kinds = [x["kind"] for x in r["problems"]]
        self.assertIn("多条现行", kinds)


class TestViews(Base):
    def test_tree_nesting(self):
        iss = self.issue()
        p = self.pos(iss["id"])
        M.argue(self.tmp, p["id"], "它在替读者算账", stance="con")
        M.argue(self.tmp, p["id"], "删掉后重量回来", stance="pro")
        rows = M.tree(self.tmp)
        self.assertEqual(len(rows), 1)
        self.assertEqual(len(rows[0]["positions"]), 1)
        self.assertEqual(len(rows[0]["positions"][0]["arguments"]), 2)

    def test_banned_terms_from_rejected_term_position(self):
        iss = self.issue("踩镲这个比喻要不要留", scope="term", chapter=1, term="踩镲")
        p = self.pos(iss["id"], "删掉这句踩镲")
        M.argue(self.tmp, p["id"], "那是作者亲笔", stance="con")
        M.decide(self.tmp, p["id"], "rejected", by="author")
        rows = M.banned_terms(self.tmp)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["term"], "踩镲")
        self.assertIn("作者亲笔", rows[0]["why"][0])

    def test_evidence_declares_it_is_not_a_conclusion(self):
        for i in range(3):
            self.issue("根基问题%d" % i, depth="root")
        ev = M.evidence(self.tmp)
        self.assertEqual(ev["recent_root"], 3)
        self.assertIn("不是结论", ev["note"])
        self.assertIn("签字", ev["note"])

    def test_anchor_ok_then_drifts(self):
        iss = M.say(self.tmp, "结尾该怎么收", scope="chapter", chapter=1)
        M.propose(self.tmp, iss["id"], "删掉点题段", quote="他把选择说成了结局")
        ch = self.tmp / "data" / "chapters"
        ch.mkdir(parents=True)
        (ch / "01.md").write_text("……他把选择说成了结局，然后又删掉。", encoding="utf-8")
        r = M.verify_anchors(self.tmp)
        self.assertEqual((r["checked"], r["ok"]), (1, 1))
        (ch / "01.md").write_text("……他把结局说成了一次选择。", encoding="utf-8")
        r2 = M.verify_anchors(self.tmp)
        self.assertEqual(r2["ok"], 0)
        self.assertEqual(len(r2["missing"]), 1, "正文改过就要报漂移，不能假装命中")

    def test_verify_without_corpus_reports_missing(self):
        iss = M.say(self.tmp, "某处", scope="chapter", chapter=2)
        M.propose(self.tmp, iss["id"], "某个写法", quote="原句")
        r = M.verify_anchors(self.tmp)
        self.assertEqual(r["corpus_files"], 0)
        self.assertEqual(len(r["missing"]), 1)

    def test_prompt_has_rejected_and_settled(self):
        iss = self.issue()
        p1 = self.pos(iss["id"], "AI 那版")
        M.argue(self.tmp, p1["id"], "不像人写的", stance="con")
        M.decide(self.tmp, p1["id"], "rejected", by="author")
        p2 = self.pos(iss["id"], "只留物象那版")
        M.decide(self.tmp, p2["id"], "accepted", by="author")
        block = M.for_prompt(self.tmp)
        self.assertIn("[已否]", block)
        self.assertIn("必须守住", block)
        self.assertIn("只留物象那版", block)


class TestLoad(Base):
    def test_broken_lines_reported(self):
        p = self.tmp / "data" / "critique" / "nodes.jsonl"
        p.parent.mkdir(parents=True)
        p.write_text(
            json.dumps({"id": "n1", "type": "issue", "text": "好行"},
                       ensure_ascii=False) + "\n"
            "{坏行}\n"
            + json.dumps({"id": "n2", "type": "谜语", "text": "未知类型"},
                         ensure_ascii=False) + "\n",
            encoding="utf-8")
        nodes, broken = M.load(self.tmp)
        self.assertEqual(len(nodes), 1)
        self.assertEqual([i for i, _ in broken], [2, 3])


class TestMigrate(Base):
    def _legacy(self):
        p = self.tmp / "data" / "critique" / "spiral.jsonl"
        p.parent.mkdir(parents=True, exist_ok=True)
        rows = [
            {"id": "c-1", "scope": "book", "level": "root", "target": "统一去 AI 味规则",
             "critique": "把作者亲笔判成 AI 味", "survives": "判据只能提示",
             "chapter": None, "term": "", "at": "2026-12-12T22:00:00"},
            {"id": "c-2", "scope": "chapter", "level": "structure", "target": "统一术式解释",
             "critique": "该分层不该统一", "chapter": 3, "term": "",
             "at": "2026-12-12T22:01:00"},
        ]
        p.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n",
                     encoding="utf-8")
        return p

    def test_dry_run_writes_nothing(self):
        p = self._legacy()
        r = M.migrate_legacy(self.tmp, p, dry_run=True)
        self.assertEqual(r["would_import"], 2)
        self.assertFalse((self.tmp / "data" / "critique" / "nodes.jsonl").exists())

    def test_write_builds_full_structure(self):
        p = self._legacy()
        r = M.migrate_legacy(self.tmp, p, dry_run=False)
        self.assertEqual(r["imported"], 2)
        nodes, _ = M.load(self.tmp)
        self.assertEqual(M.stats(self.tmp)["by_type"],
                         {"issue": 2, "position": 3, "argument": 2})
        self.assertEqual(len(M.settled(self.tmp)), 1, "survives 落成已定 position")
        self.assertEqual(len(M.open_issues(self.tmp)), 2)

    def test_refuses_when_target_not_empty(self):
        self.issue()
        p = self._legacy()
        with self.assertRaises(ValueError):
            M.migrate_legacy(self.tmp, p, dry_run=False)

    def test_carries_over_overturns(self):
        """旧账里后一条推翻前一条的 survives，迁移必须承接成 superseded。"""
        p = self.tmp / "data" / "critique" / "spiral.jsonl"
        p.parent.mkdir(parents=True, exist_ok=True)
        rows = [
            {"id": "c-1", "scope": "book", "level": "root", "target": "规则甲",
             "target_key": "去AI味规则", "critique": "根子上不成立",
             "survives": "判据只能提示，不能裁决",
             "overturns": "", "at": "2026-12-12T22:00:00"},
            {"id": "c-2", "scope": "book", "level": "root", "target": "规则乙",
             "target_key": "去AI味规则", "critique": "说话不算数",
             "overturns": "判据只能提示，不能裁决",
             "survives": "判据不得直接改稿", "at": "2026-12-12T22:01:00"},
        ]
        p.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n",
                     encoding="utf-8")
        r = M.migrate_legacy(self.tmp, p, dry_run=False)
        self.assertEqual(r["unmatched_overturns"], [])
        texts = [x["text"] for x in M.settled(self.tmp)]
        self.assertNotIn("判据只能提示，不能裁决", texts, "被推翻的不能在已定里")
        self.assertIn("判据不得直接改稿", texts)

    def test_unmatched_overturns_reported(self):
        p = self.tmp / "data" / "critique" / "spiral.jsonl"
        p.parent.mkdir(parents=True, exist_ok=True)
        row = {"id": "c-1", "scope": "book", "level": "root", "target": "甲",
               "critique": "不对", "overturns": "一句以前从没出现过的命题",
               "at": "2026-12-12T22:00:00"}
        p.write_text(json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8")
        r = M.migrate_legacy(self.tmp, p, dry_run=False)
        self.assertEqual(len(r["unmatched_overturns"]), 1, "接不上就要报出来，不能吞掉")
        opens = [x["text"] for x in M.open_issues(self.tmp)]
        self.assertTrue(any("旧账待承接" in t for t in opens),
                        "接不上的推翻关系要落成待处理 issue，不能只返回一下")


class TestCli(Base):
    def run_cli(self, *args):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = M.main(["--root", str(self.tmp)] + list(args))
        return code, buf.getvalue()

    def test_ai_cannot_sign(self):
        _, out = self.run_cli("say", "这处不对")
        iss = json.loads(
            (self.tmp / "data" / "critique" / "nodes.jsonl")
            .read_text(encoding="utf-8").splitlines()[0])["id"]
        self.run_cli("propose", iss, "某个写法")
        code, out = self.run_cli("decide", "n-不存在", "accepted")
        self.assertEqual(code, 2)
        self.assertIn("拒绝", out)

    def test_tree_and_prompt_run(self):
        self.run_cli("say", "结尾在替读者算账")
        self.assertIn("结尾", self.run_cli("tree")[1])
        self.assertIn("未结", self.run_cli("prompt")[1])


if __name__ == "__main__":
    unittest.main()
