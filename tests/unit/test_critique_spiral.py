# -*- coding: utf-8 -*-
"""critique_spiral 单测：三层粒度、螺旋链、幸存集、收敛信号。

跑法：.venv/Scripts/python.exe -m unittest tests.unit.test_critique_spiral -v
"""
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from utils import critique_spiral as C  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="spiral_"))
        self.jsonl = self.tmp / "data" / "critique" / "spiral.jsonl"

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def rec(self, **kw):
        base = dict(scope="book", critique="因为不对", target="某个东西", level="surface")
        base.update(kw)
        return C.record(self.tmp, **base)

    def lines(self):
        return [l for l in self.jsonl.read_text(encoding="utf-8").splitlines() if l.strip()]


class TestRecord(Base):
    def test_critique_required(self):
        with self.assertRaises(ValueError):
            self.rec(critique="")
        self.assertFalse(self.jsonl.exists(), "只说不行、不说为什么，不进账")

    def test_target_required(self):
        with self.assertRaises(ValueError):
            self.rec(target="  ")

    def test_level_validated(self):
        with self.assertRaises(ValueError):
            self.rec(level="深层")

    def test_term_needs_term_and_chapter(self):
        with self.assertRaises(ValueError):
            self.rec(scope="term", term="踩镲")
        with self.assertRaises(ValueError):
            self.rec(scope="term", chapter=1)

    def test_append_never_overwrites(self):
        self.rec(target="A", critique="a")
        self.rec(target="B", critique="b")
        self.assertEqual(len(self.lines()), 2)
        self.assertEqual(json.loads(self.lines()[0])["target"], "A")


class TestSpiral(Base):
    def test_same_target_forms_chain(self):
        self.rec(target="统一去 AI 味规则", critique="把亲笔判成 AI 味", level="root",
                 survives="判据只提示，不能裁决")
        self.rec(target="统一去 AI 味规则", critique="上一轮说只提示，结果还是硬改", level="root",
                 survives="判据不得直接改稿")
        rows = C.spiral(self.tmp)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["turns"], 2)
        self.assertEqual(rows[0]["deepest_level"], "root")
        self.assertIn("不得直接改稿", rows[0]["final_survivor"])

    def test_single_turn_not_listed(self):
        self.rec(target="只否过一次")
        self.assertEqual(C.spiral(self.tmp), [])

    def test_target_key_groups_rewording(self):
        """换个说法否同一件事，用显式 target_key 归组 —— 不靠算法猜语义。"""
        self.rec(target="结尾反复点题", target_key="结尾点题")
        self.rec(target="结尾的反复点题写法", target_key="结尾点题")
        rows = C.spiral(self.tmp)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["turns"], 2)


class TestSurvivors(Base):
    def test_live_and_killed(self):
        self.rec(target="A", critique="a", survives="比喻不能动")
        self.rec(target="B", critique="b", survives="结尾靠物象",
                 overturns="结尾要反复点题")
        live = C.live_survivors(self.tmp)
        texts = [r["survives"] for r in live]
        self.assertIn("比喻不能动", texts)
        self.assertIn("结尾靠物象", texts)

        # 后来的否定推翻了"比喻不能动"
        self.rec(target="C", critique="c", overturns="比喻不能动")
        live2 = C.live_survivors(self.tmp)
        self.assertNotIn("比喻不能动", [r["survives"] for r in live2])
        killed = [r for r in C.survivors(self.tmp) if r["killed_by"]]
        self.assertTrue(any(r["survives"] == "比喻不能动" for r in killed))

    def test_overturn_by_id_is_exact(self):
        """推翻关系用条目 id 引用，措辞不同也能精确承销。"""
        first = self.rec(target="A", critique="a", survives="判据只能提示，不能裁决")
        self.rec(target="B", critique="b",
                 overturns="推翻 %s：这句判据根本执行不了" % first["id"])
        live = C.live_survivors(self.tmp)
        self.assertNotIn("判据只能提示，不能裁决", [r["survives"] for r in live])
        killed = [r for r in C.survivors(self.tmp) if r["killed_by"]]
        self.assertEqual(killed[0]["killed_by_how"], "id")

    def test_overturn_by_text_is_marked_approximate(self):
        first = self.rec(target="A", critique="a", survives="判据只能提示")
        self.rec(target="B", critique="b", overturns="判据只能提示")
        killed = [r for r in C.survivors(self.tmp) if r["killed_by"]]
        self.assertEqual(killed[0]["killed_by_how"], "text")
        self.assertIsNotNone(first["id"])

    def test_empty_survives_ignored(self):
        self.rec(target="A", critique="a", survives="")
        self.assertEqual(C.live_survivors(self.tmp), [])


class TestConvergence(Base):
    def test_empty(self):
        self.assertEqual(C.convergence(self.tmp)["state"], "empty")

    def test_root_unstable(self):
        for i in range(5):
            self.rec(target="前提%d" % i, critique="根基不成立", level="root")
        self.assertEqual(C.convergence(self.tmp)["state"], "root-unstable")

    def test_stable_needs_surface_and_survivor(self):
        self.rec(target="根基", critique="彻底推翻", level="root", survives="真正的核心")
        for i in range(3):
            self.rec(target="表层%d" % i, critique="这个词不对", level="surface")
        c = C.convergence(self.tmp)
        self.assertEqual(c["state"], "stable", "最近只剩表层且留下核心 → 应收敛")
        self.assertGreaterEqual(c["surface_ratio"], 0.6)

    def test_converging_without_survivor(self):
        self.rec(target="根基", critique="推翻", level="root")
        for i in range(3):
            self.rec(target="结构%d" % i, critique="因果断了", level="structure")
        self.assertEqual(C.convergence(self.tmp)["state"], "converging")


class TestTerms(Base):
    def test_banned_terms_take_latest_reason(self):
        self.rec(scope="term", chapter=1, term="踩镲", critique="第一次误判", level="surface")
        self.rec(scope="term", chapter=1, term="踩镲", critique="是作者亲笔", level="surface")
        rows = C.banned_terms(self.tmp)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["reason"], "是作者亲笔")

    def test_only_term_scope(self):
        self.rec(target="整本的事", critique="x", level="root")
        self.assertEqual(C.banned_terms(self.tmp), [])


class TestPrompt(Base):
    def test_prompt_has_overturns_and_core(self):
        self.rec(target="反复点题", critique="替读者算账", level="structure",
                 overturns="点题能强化主题", survives="结尾靠一个具体物象")
        block = C.for_prompt(self.tmp)
        self.assertIn("不要再提", block)
        self.assertIn("反复点题", block)
        self.assertIn("经得住质疑的核心", block)
        self.assertIn("具体物象", block)

    def test_prompt_truncates_by_budget(self):
        for i in range(60):
            self.rec(target="目标%d" % i, critique="理由" * 40, level="surface")
        block = C.for_prompt(self.tmp, max_chars=600)
        self.assertLess(len(block), 1200)
        self.assertIn("见 data/critique/spiral.jsonl", block)


class TestLoad(Base):
    def test_broken_lines_reported(self):
        self.jsonl.parent.mkdir(parents=True)
        self.jsonl.write_text(
            json.dumps({"id": "1", "target": "好行", "level": "surface"}, ensure_ascii=False) + "\n"
            "{坏行}\n"
            + json.dumps({"id": "2", "target": "层级非法", "level": "很深"},
                         ensure_ascii=False) + "\n",
            encoding="utf-8")
        entries, broken = C.load(self.tmp)
        self.assertEqual(len(entries), 1)
        self.assertEqual([i for i, _ in broken], [2, 3])


class TestCli(Base):
    def run_cli(self, *args):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = C.main(["--root", str(self.tmp)] + list(args))
        return code, buf.getvalue()

    def test_record_without_critique_refuses(self):
        code, out = self.run_cli("record", "--target", "某句话", "--critique", "")
        self.assertEqual(code, 2)
        self.assertIn("拒绝记录", out)

    def test_all_views_run(self):
        self.run_cli("record", "--target", "前提", "--critique", "不成立",
                     "--level", "root", "--survives", "留下这条")
        self.run_cli("record", "--target", "前提", "--critique", "还是不成立",
                     "--level", "root", "--survives", "留下这条")
        self.assertIn("留下", self.run_cli("spiral")[1])
        self.assertIn("留下这条", self.run_cli("survivors")[1])
        self.assertIn("root-unstable", self.run_cli("convergence")[1])
        self.assertIn("不要再提", self.run_cli("prompt")[1])


if __name__ == "__main__":
    unittest.main()
