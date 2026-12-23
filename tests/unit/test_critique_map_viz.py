# -*- coding: utf-8 -*-
"""critique_map_viz 单测：只读批评地图（节点连线视图 + 列表视图）。

跑法：.venv/Scripts/python.exe -m unittest tests.unit.test_critique_map_viz -v
"""
import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from utils import critique_map as M  # noqa: E402
from utils import critique_map_viz as VIZ  # noqa: E402


class TestCritiqueMapViz(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="cmapviz_"))
        iss = M.say(self.tmp, "结尾该怎么收", depth="structure", scope="chapter", chapter=1)
        p1 = M.propose(self.tmp, iss["id"], "结尾只留一个具体物象")
        M.argue(self.tmp, p1["id"], "比点题更轻", stance="pro")
        M.decide(self.tmp, p1["id"], "rejected", by="author", note="读者看不懂")
        M.argue(self.tmp, p1["id"], "读者看不懂", stance="con")
        M.propose(self.tmp, iss["id"], "结尾用一句没说完的话收住")
        self.issue_id = iss["id"]

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_map_view_is_default_and_carries_nodes(self):
        out = VIZ.build_html(self.tmp)
        self.assertIn('id="view-map"', out)
        self.assertRegex(out, r'<main id="view-list" hidden>')
        self.assertIn('data-f="critique-map-view"', out)
        self.assertIn('data-f="critique-map-canvas"', out)
        self.assertIn('id="map-data"', out)
        self.assertIn("批评地图", out)
        for text in ("结尾该怎么收", "结尾只留一个具体物象", "结尾用一句没说完的话收住",
                     "比点题更轻", "读者看不懂"):
            self.assertIn(text, out, text)

    def test_embedded_model_has_three_node_types_and_edges(self):
        out = VIZ.build_html(self.tmp)
        m = re.search(r'<script type="application/json" id="map-data">(.*?)</script>',
                      out, re.S)
        self.assertIsNotNone(m)
        model = json.loads(m.group(1))
        self.assertEqual(len(model), 1)
        self.assertEqual(model[0]["id"], self.issue_id)
        self.assertEqual(model[0]["depth"], "structure")
        poss = model[0]["positions"]
        self.assertEqual(len(poss), 2)
        self.assertEqual([p["status"] for p in poss], ["rejected", "open"])
        self.assertEqual(len(poss[0]["args"]), 2)
        self.assertEqual([a["stance"] for a in poss[0]["args"]], ["pro", "con"])
        self.assertIn("data-node-id", out)
        self.assertIn("批评地图", out)

    def test_list_view_still_rendered(self):
        out = VIZ.build_html(self.tmp)
        self.assertIn('id="view-list" hidden', out)
        self.assertIn('<details class="issue', out)
        self.assertIn('class="pos st-no"', out)
        self.assertIn('class="arg pro"', out)
        self.assertIn('class="arg con"', out)

    def test_html_is_self_contained_no_cdn(self):
        out = VIZ.build_html(self.tmp)
        self.assertNotIn("<script src=", out)
        self.assertNotIn("<link rel=\"stylesheet\"", out)
        self.assertNotIn("cdn.", out.lower())
        self.assertIn("http://www.w3.org/2000/svg", out)

    def test_dark_mode_adds_overrides(self):
        light = VIZ.build_html(self.tmp)
        dark = VIZ.build_html(self.tmp, dark=True)
        self.assertNotIn("--bg:#1e1e21", light)
        self.assertIn("--bg:#1e1e21", dark)
        self.assertIn("#viewport{background:#1b1b1e}", dark)
        # 暗色覆盖必须排在地图基础样式之后（否则浅色画布会把暗色压回去）
        self.assertGreater(dark.index("#viewport{background:#1b1b1e}"),
                           dark.index("#viewport{position:relative"))

    def test_script_breakout_text_is_escaped(self):
        iss = M.say(self.tmp, "</script><img src=x onerror=alert(1)>",
                    depth="surface")
        out = VIZ.build_html(self.tmp)
        self.assertNotIn("</script><img", out)
        self.assertIn("\\u003c/script>", out)
        self.assertIn(iss["id"], out)
        # 列表区的文本走 html.escape，同样不能出现裸标签
        self.assertIn("&lt;/script&gt;", out)

    def test_read_only_does_not_touch_ledger(self):
        p = self.tmp / "data" / "critique" / "nodes.jsonl"
        before = p.read_bytes()
        VIZ.build_html(self.tmp)
        VIZ.build_html(self.tmp, dark=True)
        self.assertEqual(p.read_bytes(), before)

    def test_empty_ledger_does_not_crash(self):
        empty = Path(tempfile.mkdtemp(prefix="cmapviz_empty_"))
        try:
            out = VIZ.build_html(empty)
            self.assertIn("账是空的", out)
            self.assertIn('id="map-data"', out)
            self.assertIn("[]", out)
        finally:
            shutil.rmtree(empty, ignore_errors=True)

    def test_supersede_link_is_rendered_as_issue_edge(self):
        child = M.say(self.tmp, "子问题", parent=self.issue_id, depth="surface")
        out = VIZ.build_html(self.tmp)
        m = re.search(r'<script type="application/json" id="map-data">(.*?)</script>',
                      out, re.S)
        model = json.loads(m.group(1))
        by_id = {x["id"]: x for x in model}
        self.assertEqual(by_id[child["id"]]["parent"], self.issue_id)
        self.assertIn("kind: 'issue'", out)


if __name__ == "__main__":
    unittest.main(verbosity=2)
