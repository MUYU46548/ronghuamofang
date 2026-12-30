# -*- coding: utf-8 -*-
"""discuss_ledger 单测：只认墨坊自己写的数据形状。

产品模块随包发布，测试样本必须只用 `discussion.py` / `discuss_actions.py`
实际会写出的字段，不能引入任何外部格式。
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from utils import discuss_ledger as L  # noqa: E402

TOPIC_JSON = """{
  "chapter": 1,
  "topic": "结局要不要开信",
  "status": "decided",
  "rounds": 7,
  "decided_at": "2026-12-09T10:00:00",
  "constraints": {
    "must_not": ["不要写成他主动回头"],
    "must": ["信必须由她先开口"]
  }
}
"""

# 行首【结论】才算结论；正文里提到这三个字不算
TOPIC_MD = """# 第 1 章讨论：结局要不要开信

> 只追加：每轮一行。定稿时由作者拍板写【结论】。

【结论】开信，但不能写信的内容。
"""

ACTIONS_JSON = """{
  "chapter": 1,
  "topic": "结局要不要开信",
  "items": [
    {"id": "act_1", "kind": "refine_paragraph", "why": "这段该收住",
     "status": "dismissed", "at": "2026-12-09T11:00:00"},
    {"id": "act_2", "kind": "rewrite_chapter", "why": "整章节奏塌",
     "status": "pending", "at": "2026-12-09T12:00:00"},
    {"id": "act_3", "kind": "refine_paragraph", "why": "已处理的不进账",
     "status": "started", "at": "2026-12-09T13:00:00"}
  ]
}
"""

EMPTY_JSON = """{
  "chapter": 2, "topic": "问答会不会太多", "status": "open",
  "rounds": 0, "constraints": null
}
"""


class Fixture(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.tmp = Path(tempfile.mkdtemp(prefix="dlg_"))
        d = self.tmp / "data" / "discuss" / "01"
        d.mkdir(parents=True)
        (d / "结局要不要开信.json").write_text(TOPIC_JSON, encoding="utf-8")
        (d / "结局要不要开信.md").write_text(TOPIC_MD, encoding="utf-8")
        (d / "结局要不要开信.actions.json").write_text(ACTIONS_JSON, encoding="utf-8")
        d2 = self.tmp / "data" / "discuss" / "02"
        d2.mkdir(parents=True)
        (d2 / "问答会不会太多.json").write_text(EMPTY_JSON, encoding="utf-8")
        d3 = self.tmp / "data" / "discuss" / "03"
        d3.mkdir(parents=True)
        (d3 / "坏文件.json").write_text("{不是合法 json", encoding="utf-8")

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)


class TestParse(Fixture):
    def test_buckets(self):
        rep = L.collect(self.tmp)
        c = rep["counts"]
        self.assertEqual(c[L.BUCKET_DECIDED], 3, "2 条 constraints + 1 条行首结论")
        self.assertEqual(c[L.BUCKET_REJECTED], 1)
        self.assertEqual(c[L.BUCKET_PENDING], 1)
        self.assertEqual(c["total"], 5, "started 状态不进账")

    def test_mid_line_conclusion_not_counted(self):
        rep = L.collect(self.tmp)
        claims = [e["claim"] for e in rep["entries"]]
        self.assertFalse(any("拍板写" in x for x in claims), "正文提到结论不能当结论")
        self.assertIn("开信，但不能写信的内容。", claims)

    def test_reason_missing_flagged(self):
        rep = L.collect(self.tmp)
        rej = [e for e in rep["entries"] if e["bucket"] == L.BUCKET_REJECTED]
        self.assertEqual(len(rej), 1)
        self.assertTrue(rej[0]["reason_missing"])
        self.assertEqual(rep["counts"]["reason_missing"], 1)

    def test_reason_recorded_when_provided(self):
        import json
        p = self.tmp / "data" / "discuss" / "01" / "结局要不要开信.actions.json"
        data = json.loads(p.read_text(encoding="utf-8"))
        data["items"][0]["reason"] = "这条建议方向不对"
        p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        rep = L.collect(self.tmp)
        rej = [e for e in rep["entries"] if e["bucket"] == L.BUCKET_REJECTED]
        self.assertFalse(rej[0]["reason_missing"])
        self.assertEqual(rej[0]["reason"], "这条建议方向不对")
        self.assertEqual(rep["counts"]["reason_missing"], 0)
        md = L.render_md(rep)
        self.assertIn("理由：这条建议方向不对", md)
        self.assertNotIn("没有记理由", md)

    def test_empty_topic_and_broken(self):
        rep = L.collect(self.tmp)
        self.assertEqual([t["topic"] for t in rep["empty_topics"]], ["问答会不会太多"])
        self.assertEqual(len(rep["broken"]), 1)
        self.assertIn("坏文件.json", rep["broken"][0][0])

    def test_render_points_at_gaps(self):
        md = L.render_md(L.collect(self.tmp))
        self.assertIn("没有记理由", md)
        self.assertIn("零轮落地", md)
        self.assertIn("坏文件.json", md)

    def test_dry_run_writes_nothing(self):
        before = sorted(p for p in self.tmp.rglob("*") if p.is_file())
        L.main(["--root", str(self.tmp), "--out", str(self.tmp / "out")])
        after = sorted(p for p in self.tmp.rglob("*") if p.is_file())
        self.assertEqual(before, after)

    def test_write_creates_two_files(self):
        out = self.tmp / "out"
        paths = [Path(p) for p in L.write_out(L.collect(self.tmp), out)]
        self.assertTrue(all(p.exists() for p in paths))
        self.assertIn("讨论账", (out / "ledger.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
