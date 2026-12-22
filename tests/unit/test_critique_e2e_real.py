# -*- coding: utf-8 -*-
"""真稿端到端：用环境变量指定的真稿 docx 取真实句子建账，走完整条链路。

验证的是链路，不是 UI：记问题 -> 提写法 -> 论证 -> 定/否 -> 改写版本 -> 取代
-> 锚点复验 -> 自检 -> 导出 -> 注入块。真稿不存在时整组 SKIP。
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
class TestRealEndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(tempfile.mkdtemp(prefix="e2e_real_"))
        raw = CM._docx_text(SRC)
        lines = [x.strip() for x in raw.splitlines()
                 if 18 <= len(x.strip()) <= 110 and "PAGEREF" not in x and "TOC" not in x]
        if len(lines) < 8:
            raise unittest.SkipTest("真稿可用句子太少")
        step = max(1, len(lines) // 9)
        cls.picks = [lines[i] for i in range(step, len(lines), step)][:8]

        q = cls.picks
        book = SRC.stem
        # 表层：词
        cls.i1 = CM.say(cls.root, "这个比喻是不是太用力", depth="surface", scope="term",
                         chapter=1, term="深埋", quote=q[0], book=book)
        p1 = CM.propose(cls.root, cls.i1["id"], "把比喻砍掉，只留动作", quote=q[0])
        CM.argue(cls.root, p1["id"], "砍掉之后重量回来了", stance="pro")
        CM.decide(cls.root, p1["id"], "accepted", by="author")

        # 结构
        cls.i3 = CM.say(cls.root, "这一章的转折是不是硬凑", depth="structure",
                         scope="chapter", chapter=3, quote=q[2], book=book)
        p3 = CM.propose(cls.root, cls.i3["id"], "前面补一处伏笔", quote=q[2])
        CM.argue(cls.root, p3["id"], "补了伏笔转折才成立", stance="pro")
        CM.decide(cls.root, p3["id"], "accepted", by="author")
        p3b = CM.propose(cls.root, cls.i3["id"], "把转折整体删掉", quote=q[2])
        CM.decide(cls.root, p3b["id"], "rejected", by="author")

        # 根基 + 版本链
        cls.i4 = CM.say(cls.root, "整本书的前提站不站得住", depth="root", scope="book",
                         quote=q[5], book=book)
        p4 = CM.propose(cls.root, cls.i4["id"], "前提是记忆可以被继承", quote=q[5])
        CM.decide(cls.root, p4["id"], "accepted", by="author")
        cls.v2 = CM.revise(cls.root, p4["id"], "前提是记忆可以被继承，代价是遗忘")
        CM.decide(cls.root, cls.v2["id"], "accepted", by="author")
        cls.p4 = p4["id"]

        # 同一条被否两次
        cls.i5 = CM.say(cls.root, "结尾要不要点题", depth="surface", scope="chapter",
                        chapter=4, quote=q[3], book=book)
        for text, why in (("结尾再点一次题", "点题是在替读者算账"),
                          ("换个说法再点一次", "换说法还是点题")):
            p = CM.propose(cls.root, cls.i5["id"], text)
            CM.argue(cls.root, p["id"], why, stance="con")
            CM.decide(cls.root, p["id"], "rejected", by="author")
        last = CM.propose(cls.root, cls.i5["id"], "结尾只留一个具体物象")
        CM.decide(cls.root, last["id"], "accepted", by="author")

    @classmethod
    def tearDownClass(cls):
        import shutil
        shutil.rmtree(cls.root, ignore_errors=True)

    def test_doctor_clean(self):
        d = CM.doctor(self.root)
        self.assertTrue(d["ok"], d["problems"])

    def test_anchors_all_hit_on_real_text(self):
        r = CM.verify_anchors(self.root, texts_dir=SRC.parent)
        self.assertGreaterEqual(r["checked"], 5)
        self.assertEqual(r["missing"], [], "真稿里的原句不该报漂移")

    def test_version_chain(self):
        chain = CM.versions(self.root, self.v2["id"])
        self.assertEqual(len(chain), 2)
        self.assertEqual(chain[0]["status"], "superseded")
        self.assertEqual(chain[1]["status"], "accepted")

    def test_export_and_prompt(self):
        ex = CM.export_markdown(self.root)
        pr = CM.for_prompt(self.root, 1200)
        self.assertIn("批评账", ex)
        self.assertGreater(len(ex), 300)
        self.assertLessEqual(len(pr), 1600, "注入块要守住预算")
        self.assertIn("已被取代", pr, "改写掉的旧版该标'已被取代'")

    def test_timeline_ordered(self):
        rows = CM.timeline(self.root)
        self.assertGreater(len(rows), 10)
        times = [r["at"] for r in rows]
        self.assertEqual(times, sorted(times), "否史必须按时间")


if __name__ == "__main__":
    unittest.main()
