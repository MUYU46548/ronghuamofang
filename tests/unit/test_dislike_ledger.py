# -*- coding: utf-8 -*-
"""dislike_ledger 单测：只测本模块自己定义的行为，不依赖任何主流程。

跑法：.venv/Scripts/python.exe -m unittest tests.unit.test_dislike_ledger -v
"""
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from utils import dislike_ledger as D  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="dislike_"))
        self.jsonl = self.tmp / "data" / "rejects" / "dislikes.jsonl"

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def lines(self):
        if not self.jsonl.exists():
            return []
        return [l for l in self.jsonl.read_text(encoding="utf-8").splitlines() if l.strip()]


class TestRecord(Base):
    def test_reason_required(self):
        with self.assertRaises(ValueError):
            D.record(self.tmp, "text", "这句像踩镲", "")
        self.assertFalse(self.jsonl.exists(), "没理由的否定不该落盘")

    def test_claim_required(self):
        with self.assertRaises(ValueError):
            D.record(self.tmp, "text", "  ", "是作者亲笔")

    def test_unknown_kind_rejected(self):
        with self.assertRaises(ValueError):
            D.record(self.tmp, "nonsense", "x", "因为不对")

    def test_append_never_overwrites(self):
        D.record(self.tmp, "text", "第一条", "理由一")
        D.record(self.tmp, "suggestion", "第二条", "理由二")
        self.assertEqual(len(self.lines()), 2)
        first = json.loads(self.lines()[0])
        self.assertEqual(first["claim"], "第一条", "第二条不能冲掉第一条")

    def test_entry_shape(self):
        e = D.record(self.tmp, "style", "整章都是破折号", "读起来像 AI", chapter=3)
        row = json.loads(self.lines()[0])
        self.assertEqual(sorted(row), sorted(e))
        self.assertEqual(row["chapter"], 3)
        self.assertIsNone(row["para_hash"] or None)
        self.assertTrue(row["id"].startswith("d-"))


class TestLoad(Base):
    def test_broken_line_counted_not_hidden(self):
        self.jsonl.parent.mkdir(parents=True)
        self.jsonl.write_text(
            json.dumps({"id": "x", "kind": "text", "claim": "好行", "reason": "r"},
                       ensure_ascii=False) + "\n"
            + "{不是 json}\n"
            + json.dumps({"id": "y", "kind": "text", "reason": "缺 claim"},
                         ensure_ascii=False) + "\n",
            encoding="utf-8")
        entries, broken = D.load(self.tmp)
        self.assertEqual(len(entries), 1)
        self.assertEqual([i for i, _ in broken], [2, 3])

    def test_empty_file(self):
        self.assertEqual(D.load(self.tmp), ([], []))


class TestRepeat(Base):
    def test_rewrite_hits(self):
        D.record(self.tmp, "suggestion", "不要写成他主动回头", "这违背他的动机")
        hits = D.find_repeat(self.tmp, "不要写成他主动回去", threshold=0.3)
        self.assertEqual(len(hits), 1)
        self.assertGreaterEqual(hits[0]["score"], 0.4)

    def test_paraphrase_still_hits(self):
        """换个说法也要能抓住 —— 这是防重提的真正场景。"""
        D.record(self.tmp, "suggestion", "汇总 data/discuss 就能撑住几十轮会话的成果",
                 "墨坊内唯一讨论 rounds=0，几十轮在体外")
        hits = D.find_repeat(self.tmp, "扫一遍讨论目录就能汇总出几十轮的成果", threshold=0.3)
        self.assertEqual(len(hits), 1, "改写句必须命中，否则 AI 换个说法就绕过")
        self.assertIn("rounds=0", hits[0]["entry"]["reason"])

    def test_unrelated_still_scores_zero(self):
        D.record(self.tmp, "suggestion", "汇总 data/discuss 就能撑住几十轮会话的成果", "在体外")
        self.assertEqual(D.find_repeat(self.tmp, "第三章的时间线要按年表排", threshold=0.3), [])

    def test_unrelated_misses(self):
        D.record(self.tmp, "suggestion", "不要写成他主动回头", "这违背他的动机")
        self.assertEqual(D.find_repeat(self.tmp, "信必须由她先开口"), [])

    def test_raw_is_checked_too(self):
        D.record(self.tmp, "text", "这句像踩镲", "不是 AI 味，是作者亲笔",
                 raw="像一声踩镲不是AI味，是我亲笔")
        hits = D.find_repeat(self.tmp, "像一声踩镲不是AI味")
        self.assertTrue(hits, "作者原话也要能命中")


class TestPrompt(Base):
    def test_empty(self):
        self.assertEqual(D.for_prompt(self.tmp), "")

    def test_reason_must_appear(self):
        D.record(self.tmp, "text", "这句像踩镲", "是作者亲笔，动它就是改坏稿")
        block = D.for_prompt(self.tmp)
        self.assertIn("不要再提", block)
        self.assertIn("作者亲笔", block, "注入块必须带理由，否则模型不知道边界")

    def test_limit_and_rest(self):
        for i in range(25):
            D.record(self.tmp, "suggestion", "建议%d号" % i, "理由%d" % i)
        block = D.for_prompt(self.tmp, limit=20)
        self.assertIn("另有 5 条", block)
        self.assertEqual(block.count("- 【"), 20, "条目数要卡在 limit 上")


class TestStats(Base):
    def test_counts(self):
        D.record(self.tmp, "text", "a1", "r1")
        D.record(self.tmp, "text", "a2", "r2")
        D.record(self.tmp, "system", "a3", "r3")
        s = D.stats(self.tmp)
        self.assertEqual(s["total"], 3)
        self.assertEqual(s["by_kind"], {"text": 2, "system": 1})
        self.assertEqual(s["reason_missing"], 0)


class TestCli(Base):
    def run_cli(self, *args):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = D.main(["--root", str(self.tmp)] + list(args))
        return code, buf.getvalue()

    def test_record_without_reason_refuses(self):
        code, out = self.run_cli("record", "--claim", "这句话", "--reason", "")
        self.assertEqual(code, 2)
        self.assertIn("拒绝记录", out)
        self.assertEqual(self.lines(), [])

    def test_check_reports_hit(self):
        self.run_cli("record", "--claim", "不要写成他主动回头", "--reason", "违背动机")
        code, out = self.run_cli("check", "--claim", "不要写成他主动回去")
        self.assertEqual(code, 0)
        self.assertIn("仅供参考", out, "判重结果必须标注不可作拦截判据")
        self.assertIn("1 条", out)

    def test_prompt_and_stats_run(self):
        self.run_cli("record", "--claim", "这句像踩镲", "--reason", "作者亲笔")
        _, out = self.run_cli("prompt")
        self.assertIn("作者亲笔", out)
        _, out = self.run_cli("stats")
        self.assertIn("总 1 条", out)


if __name__ == "__main__":
    unittest.main()
