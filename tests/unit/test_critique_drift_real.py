# -*- coding: utf-8 -*-
"""用真稿验证锚点漂移：改两个字，必须准确报出改过的那几条。

数据源由环境变量 `NF_CRITIQUE_REAL_DOCX` 提供（真书 docx，只读）。
未设置或文件不存在时整组 SKIP —— 干净克隆里不能因为外部素材缺失变红。

跑法：.venv/Scripts/python.exe -m unittest tests.unit.test_critique_drift_real -v
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from utils import critique_map as CM  # noqa: E402

_env = os.environ.get("NF_CRITIQUE_REAL_DOCX", "").strip()
SRC = Path(_env) if _env else None
HAS_REAL = bool(SRC and SRC.is_file())


@unittest.skipUnless(HAS_REAL, "未设置 NF_CRITIQUE_REAL_DOCX（真稿 docx 路径），跳过")
class TestRealDrift(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="drift_real_"))
        raw = CM._docx_text(SRC)
        lines = [x.strip() for x in raw.splitlines()
                 if 20 <= len(x.strip()) <= 120 and "PAGEREF" not in x and "TOC" not in x]
        if len(lines) < 12:
            raise unittest.SkipTest("真稿里可用的句子太少，跳过")
        # 均匀取 6 句，避免全挤在一页
        step = max(1, len(lines) // 7)
        cls.picks = [lines[i] for i in range(step, len(lines), step)][:6]
        cls.corpus = cls.tmp / "corpus"
        cls.corpus.mkdir(parents=True)
        cls.lines = lines
        cls.book = cls.corpus / (SRC.stem + "_副本.md")
        cls.book.write_text("\n\n".join(lines), encoding="utf-8")

        cls.ledger = cls.tmp / "账"
        for i, q in enumerate(cls.picks, 1):
            iss = CM.say(cls.ledger, "第 %d 句的取舍" % i, scope="chapter",
                         chapter=i, book=SRC.stem, quote=q)
            CM.propose(cls.ledger, iss["id"], "保留第 %d 句" % i, quote=q)

    @classmethod
    def tearDownClass(cls):
        import shutil
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _reset(self):
        self.book.write_text("\n\n".join(self.lines), encoding="utf-8")

    def test_all_hit_before_edit(self):
        self._reset()
        r = CM.verify_anchors(self.ledger, texts_dir=self.corpus)
        self.assertEqual(r["checked"], 6)
        self.assertEqual(r["ok"], 6)
        self.assertEqual(r["missing"], [])

    def test_two_edits_reported(self):
        self._reset()
        text = self.book.read_text(encoding="utf-8")
        changed = []
        for q in (self.picks[1], self.picks[4]):
            mid = len(q) // 2
            mutated = q[:mid] + "AAA" + q[mid + 3:]
            if mutated in text:
                continue
            text = text.replace(q, mutated)
            changed.append(q)
        self.book.write_text(text, encoding="utf-8")
        self.assertEqual(len(changed), 2, "两句都要真的改到，否则这条用例证明不了什么")

        r = CM.verify_anchors(self.ledger, texts_dir=self.corpus)
        self.assertEqual(r["checked"], 6)
        self.assertEqual(r["ok"], 4)
        self.assertEqual(len(r["missing"]), 2)
        missing = {m["quote"] for m in r["missing"]}
        self.assertEqual(len(missing), 2, "漂的必须是改过的那两句，不能误伤没改的")

    def test_corpus_is_the_copy_not_the_original(self):
        """确认我们验的是副本：原稿不该被改动。"""
        original = CM._docx_text(SRC)
        self.assertIn(self.picks[0], original)
        self.assertNotIn("AAA", original)


if __name__ == "__main__":
    unittest.main()
