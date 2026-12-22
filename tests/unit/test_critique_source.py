# -*- coding: utf-8 -*-
"""critique_source 单测：列文件、切段、按原句定位。

跑法：.venv/Scripts/python.exe -m unittest tests.unit.test_critique_source -v
"""
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from utils import critique_source as S  # noqa: E402


def make_docx(path, paras):
    xml = "".join("<w:p><w:r><w:t>%s</w:t></w:r></w:p>" % p for p in paras)
    with zipfile.ZipFile(str(path), "w") as z:
        z.writestr("word/document.xml",
                   "<w:document><w:body>%s</w:body></w:document>" % xml)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="src_"))

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)


class TestParagraphs(Base):
    def test_docx_paragraphs(self):
        p = self.tmp / "甲.docx"
        make_docx(p, ["第一段。", "第二段。", "第三段。"])
        self.assertEqual(S.paragraphs(p), ["第一段。", "第二段。", "第三段。"])

    def test_markdown_paragraphs(self):
        p = self.tmp / "乙.md"
        p.write_text("第一段。\n\n第二段。\n\n\n第三段。", encoding="utf-8")
        self.assertEqual(S.paragraphs(p), ["第一段。", "第二段。", "第三段。"])

    def test_broken_docx(self):
        p = self.tmp / "坏.docx"
        p.write_bytes(b"not a zip")
        self.assertEqual(S.paragraphs(p), [])


class TestSources(Base):
    def test_list_sources(self):
        make_docx(self.tmp / "甲.docx", ["一段"])
        (self.tmp / "乙.md").write_text("一段", encoding="utf-8")
        (self.tmp / "无关.pdf").write_bytes(b"x")
        rows = S.list_sources(self.tmp)
        names = [r["name"] for r in rows]
        self.assertIn("甲.docx", names)
        self.assertIn("乙.md", names)
        self.assertNotIn("无关.pdf", names)
        self.assertTrue(all("paragraphs" in r for r in rows))


class TestLocate(Base):
    def test_locate_with_context(self):
        p = self.tmp / "甲.docx"
        make_docx(p, ["更前一段。", "开头。", "盐埕的船靠岸时，风先从跳板上过来。", "结尾。", "更后一段。"])
        hit = S.locate(self.tmp, "盐埕的船靠岸时")
        self.assertIsNotNone(hit)
        self.assertEqual(hit["index"], 2)
        self.assertIn("开头。", hit["before"])
        self.assertIn("更前一段。", hit["before"], "要能给两段前文")
        self.assertIn("结尾。", hit["after"])
        self.assertIn("更后一段。", hit["after"], "要能给两段后文")

    def test_locate_normalizes_punctuation(self):
        p = self.tmp / "乙.md"
        p.write_text("他说：我们走。", encoding="utf-8")
        hit = S.locate(self.tmp, "他说我们走")
        self.assertIsNotNone(hit, "归一化后标点差异不该阻止命中")

    def test_locate_missing_returns_none(self):
        p = self.tmp / "丙.md"
        p.write_text("完全不同的内容。", encoding="utf-8")
        self.assertIsNone(S.locate(self.tmp, "这句话不存在"))

    def test_locate_respects_book(self):
        make_docx(self.tmp / "甲书.docx", ["同一句话。"])
        make_docx(self.tmp / "乙书.docx", ["同一句话。"])
        hit = S.locate(self.tmp, "同一句话", book="乙书")
        self.assertIsNotNone(hit)
        self.assertIn("乙书", hit["name"])

    def test_locate_reports_chapter_title(self):
        d = self.tmp / "章.docx"
        make_docx(d, ["第3章 白盐与夜班", "盐埕的船靠岸时，风先从跳板上过来。"])
        hit = S.locate(self.tmp, "盐埕的船靠岸时")
        self.assertEqual(hit["chapter"], "第3章 白盐与夜班")

    def test_no_chapter_title_is_empty(self):
        d = self.tmp / "无章.md"
        d.write_text("只有一段。", encoding="utf-8")
        hit = S.locate(self.tmp, "只有一段")
        self.assertEqual(hit["chapter"], "")

    def test_locate_empty_quote(self):
        self.assertIsNone(S.locate(self.tmp, "  "))


if __name__ == "__main__":
    unittest.main()
