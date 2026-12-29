# -*- coding: utf-8 -*-
"""成品水印（Word 页眉）验收：做在 docx 层，不碰 PDF，不引新依赖。

判据：
  1. 有文字 → 每页页眉里出现 VML 文字水印；正文一个字都不多；
  2. 空文字 / None → 完全不加（不留空页眉 part）；
  3. 模板模式 → 水印写进记忆文档副本，模板文件本体一个字节都不动；
  4. 多节共享页眉 → 只写一份，不叠两层；首页不同 / 奇偶页不同 → 各页眉都覆盖；
  5. 特殊字符（& < > "）→ XML 转义后仍可打开；
  6. 配置字段 book.watermark_text：可写、注释保留、80 字上限、空 = 关闭；
  7. 两条 Word 导出路径都真的把字段传给了 md_to_docx；不新增 PDF 写出依赖。

用法：python tests/unit/test_docx_watermark.py
"""
import hashlib
import io
import re
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

try:
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
except Exception:                                      # noqa: BLE001
    pass

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from docx import Document                                  # noqa: E402
from docx.enum.section import WD_SECTION                   # noqa: E402

import stage7_convert as s7                                # noqa: E402
from utils.docx_watermark import (MAX_CHARS, apply_watermark,   # noqa: E402
                                  normalize_watermark_text)
from utils.project_config import set_book_fields           # noqa: E402

PASS, FAIL = [], []
WM = "样稿 · 水印"
SAMPLE_MD = ("# 样稿\n\n"
             "## 第1章 占位章\n\n"
             "这是一段占位正文，不含任何真实作品内容。\n")
TEMPLATE = ROOT / "templates" / "出厂预设模板.docx"


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  → " + str(detail)[:220]) if detail else ""))


def _zip_xml(path):
    with zipfile.ZipFile(path) as z:
        return {n: z.read(n).decode("utf-8")
                for n in z.namelist() if n.endswith(".xml")}


def _headers(items):
    return {n: x for n, x in items.items()
            if re.match(r"word/header\d+\.xml$", n)}


def _sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def case_plain_docx(tmp):
    print("\n--- 1. 普通路径：水印进页眉、正文干净 ---")
    out = tmp / "basic.docx"
    s7.md_to_docx(SAMPLE_MD, out, book_title="样稿", author="占位作者",
                  watermark_text=WM, page_break=False)
    items = _zip_xml(out)
    hdrs = _headers(items)
    check("只生成 1 个页眉 part", len(hdrs) == 1, list(hdrs))
    hx = "\n".join(hdrs.values())
    check("页眉里有 WordArt/VML 文字水印",
          "PowerPlusWaterMarkObject" in hx and "<v:textpath" in hx)
    check("水印文字原样写入 string 属性", ('string="%s"' % WM) in hx)
    check("水印斜 45°（rotation:315）", "rotation:315" in hx)
    check("正文 document.xml 不含水印文字", WM not in items.get("word/document.xml", ""))

    doc = Document(str(out))
    check("成品能被 python-docx 正常打开且正文字数正常",
          any("占位正文" in p.text for p in doc.paragraphs)
          and all(WM not in p.text for p in doc.paragraphs))
    check("页眉不是空的（确实写进了该节 header）",
          doc.sections[0].header.is_linked_to_previous is False)


def case_blank(tmp):
    print("\n--- 2. 空文字：完全不加 ---")
    for label, val in (("空串", ""), ("None", None)):
        out = tmp / ("blank_%s.docx" % ("none" if val is None else "empty"))
        s7.md_to_docx(SAMPLE_MD, out, book_title="样稿", author="占位作者",
                      watermark_text=val, page_break=False)
        hdrs = _headers(_zip_xml(out))
        check("%s → 无水印 shape" % label,
              all("textpath" not in x for x in hdrs.values()), list(hdrs))
        check("%s → 不留空页眉 part" % label, len(hdrs) == 0, list(hdrs))

    d = Document()
    n = apply_watermark(d, "   ")
    check("纯空白 apply_watermark → 返回 0", n == 0, n)
    out = tmp / "blank_direct.docx"
    d.save(str(out))
    check("纯空白 → 不创建页眉", len(_headers(_zip_xml(out))) == 0)


def case_template(tmp):
    print("\n--- 3. 模板模式：不改模板本体 ---")
    before = _sha(TEMPLATE)
    out = tmp / "template.docx"
    s7.md_to_docx(SAMPLE_MD, out, book_title="样稿", author="占位作者",
                  template_path=str(TEMPLATE), watermark_text=WM, page_break=False)
    hx = "\n".join(_headers(_zip_xml(out)).values())
    check("模板模式加水印成功", ("<v:textpath" in hx) and (WM in hx))
    check("模板文件 sha256 未变", _sha(TEMPLATE) == before)
    items = _zip_xml(out)
    check("模板模式正文 document.xml 不含水印", WM not in items.get("word/document.xml", ""))
    Document(str(out))
    check("模板模式成品可打开", True)


def case_sections(tmp):
    print("\n--- 4. 多节 / 首页不同 / 奇偶页不同 ---")
    d = Document()
    d.add_paragraph("占位正文")
    d.add_section(WD_SECTION.NEW_PAGE)
    d.add_paragraph("占位正文二")
    n = apply_watermark(d, WM)
    out = tmp / "linked.docx"
    d.save(str(out))
    hdrs = _headers(_zip_xml(out))
    check("两节共享页眉：只写 1 个 part", n == 1 and len(hdrs) == 1, (n, list(hdrs)))

    d2 = Document()
    d2.settings.odd_and_even_pages_header_footer = True
    d2.sections[0].different_first_page_header_footer = True
    n2 = apply_watermark(d2, WM)
    out2 = tmp / "odd_even.docx"
    d2.save(str(out2))
    hdrs2 = _headers(_zip_xml(out2))
    check("默认+首页+偶页 → 3 个页眉都加水印",
          n2 == 3 and len(hdrs2) == 3
          and all("<v:textpath" in x for x in hdrs2.values()),
          (n2, list(hdrs2)))


def case_escape(tmp):
    print("\n--- 5. 特殊字符转义 ---")
    txt = 'A&B <样稿> "水印"'
    out = tmp / "escaped.docx"
    s7.md_to_docx(SAMPLE_MD, out, book_title="样稿", author="占位作者",
                  watermark_text=txt, page_break=False)
    hx = "\n".join(_headers(_zip_xml(out)).values())
    check("& < > \" 都被 XML 转义",
          "A&amp;B &lt;样稿&gt; &quot;水印&quot;" in hx,
          hx[hx.find("string="):hx.find("string=") + 80] if "string=" in hx else "")
    Document(str(out))
    check("带特殊字符的成品仍可打开", True)
    check("normalize 把换行/连续空白压成单行",
          normalize_watermark_text(" 样稿\n·\t水印 ") == "样稿 · 水印")
    check("normalize(None) 是空串", normalize_watermark_text(None) == "")


def case_config(tmp):
    print("\n--- 6. book.watermark_text 配置字段 ---")
    root = tmp / "ws"
    (root / "config").mkdir(parents=True)
    pj = root / "config" / "project.yaml"
    pj.write_text(
        "# 测试项目配置\n"
        "book:\n"
        "  name: \"样稿\"\n"
        "  # 注释要保住\n"
        "  watermark_text: \"\"\n",
        encoding="utf-8")
    ok, msg = set_book_fields({"watermark_text": WM}, root=str(root))
    text = pj.read_text(encoding="utf-8")
    check("写入成功", ok, msg)
    check("注释原样保留", "# 注释要保住" in text and "# 测试项目配置" in text)
    from utils.config_io import load_config_yaml
    back = load_config_yaml(pj) or {}
    check("回读值就是水印文字", (back.get("book") or {}).get("watermark_text") == WM,
          back.get("book"))

    ok2, msg2 = set_book_fields({"watermark_text": "样稿\n水印"}, root=str(root))
    back2 = load_config_yaml(pj) or {}
    check("换行压成一行", ok2 and (back2.get("book") or {}).get("watermark_text") == "样稿 水印",
          msg2)

    ok3, msg3 = set_book_fields({"watermark_text": "长" * (MAX_CHARS + 1)}, root=str(root))
    back3 = load_config_yaml(pj) or {}
    check("超 80 字被拒且不落盘",
          (not ok3) and (back3.get("book") or {}).get("watermark_text") == "样稿 水印",
          msg3)

    ok4, msg4 = set_book_fields({"watermark_text": ""}, root=str(root))
    back4 = load_config_yaml(pj) or {}
    check("空串 = 关闭（落盘为空）",
          ok4 and (back4.get("book") or {}).get("watermark_text") == "", msg4)


def case_wiring():
    print("\n--- 7. 两条导出路径都接通；不引 PDF 写出库 ---")
    s7src = (ROOT / "scripts" / "stage7_convert.py").read_text(encoding="utf-8")
    pmsrc = (ROOT / "scripts" / "nf_api_domains" / "post_misc.py").read_text(encoding="utf-8")
    bfsrc = (ROOT / "scripts" / "nf_api_domains" / "book_fields.py").read_text(encoding="utf-8")
    wmsrc = (ROOT / "scripts" / "utils" / "docx_watermark.py").read_text(encoding="utf-8")
    check("阶段 7 从 project.yaml 取字段并传给 md_to_docx",
          'watermark_text = (book.get("watermark_text")' in s7src
          and "watermark_text=watermark_text" in s7src)
    check("导出面板 /export/word 取字段并传给 md_to_docx",
          'watermark_text = (book.get("watermark_text")' in pmsrc
          and "watermark_text=watermark_text" in pmsrc)
    check("book_fields 可读可写 watermark_text",
          '"watermark_text"' in bfsrc)
    check("水印实现不 import PDF 库 / 不新增依赖",
          ("import pymupdf" not in wmsrc and "import fitz" not in wmsrc
           and "pypdf" not in wmsrc and "reportlab" not in wmsrc))
    req = (ROOT / "requirements.txt").read_text(encoding="utf-8")
    deps = [ln.strip() for ln in req.splitlines()
            if ln.strip() and not ln.strip().startswith("#")]
    check("requirements.txt 没有 pymupdf / pypdf / reportlab 依赖行",
          not any(re.match(r"(?i)(pymupdf|pypdf|reportlab)", d) for d in deps),
          [d for d in deps if re.match(r"(?i)(pymupdf|pypdf|reportlab)", d)])


def main():
    tmp = Path(tempfile.mkdtemp(prefix="docxwm_"))
    try:
        case_plain_docx(tmp)
        case_blank(tmp)
        case_template(tmp)
        case_sections(tmp)
        case_escape(tmp)
        case_config(tmp)
        case_wiring()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("\n==== 结果: PASS %d / FAIL %d ====" % (len(PASS), len(FAIL)))
    if FAIL:
        print("失败项：")
        for f in FAIL:
            print("  - " + f)
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
