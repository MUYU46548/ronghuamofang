# -*- coding: utf-8 -*-
"""成品水印（Word 层）：把一行文字水印写进 docx 的页眉。

为什么做在 docx、不做在 PDF：
- 用户最终都是把 Word 另存为 PDF；水印放在页眉里，另存后保留；
- 墨坊不写 PDF（不引 PyMuPDF 等写 PDF 的库，也不多背一套渲染栈）。

实现：VML WordArt（Word 自带文字水印用的就是它），**不引任何新依赖**。
形状绝对定位在页眉、居中、斜 45°、淡灰，不占正文版面；正文一个字不变。
水印文字留空 = 不加；只改导出时的内存文档，不写回模板文件本体。
"""
from __future__ import annotations

from xml.sax.saxutils import escape as _xml_escape

from docx.oxml import parse_xml

MAX_CHARS = 80

_NS = (
    'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
    'xmlns:v="urn:schemas-microsoft-com:vml" '
    'xmlns:o="urn:schemas-microsoft-com:office:office" '
    'xmlns:w10="urn:schemas-microsoft-com:office:word"'
)


def normalize_watermark_text(text):
    """水印只能是单行：把换行/多余空白压成空格，并去掉首尾空白。"""
    return " ".join(str(text or "").split())


def watermark_pict_xml(text, width_pt, height_pt, shape_no=1):
    """生成 Word 文字水印的 `<w:pict>` XML（VML WordArt）。"""
    shape_id = "PowerPlusWaterMarkObject%d" % shape_no
    spid = "_x0000_s%d" % (1024 + shape_no)
    escaped = _xml_escape(text, {'"': "&quot;"})
    return (
        '<w:pict %s>'
        '<v:shapetype id="_x0000_t136" coordsize="21600,21600" o:spt="136" '
        'adj="10800" path="m@7,l@8,m@5,21600l@6,21600e">'
        '<v:formulas>'
        '<v:f eqn="sum #0 0 10800"/><v:f eqn="prod #0 2 1"/>'
        '<v:f eqn="sum 21600 0 @1"/><v:f eqn="sum 0 0 @2"/>'
        '<v:f eqn="sum 21600 0 @3"/><v:f eqn="if @0 @3 0"/>'
        '<v:f eqn="if @0 21600 @1"/><v:f eqn="if @0 0 @2"/>'
        '<v:f eqn="if @0 @4 21600"/><v:f eqn="mid @5 @6"/>'
        '<v:f eqn="mid @8 @5"/><v:f eqn="mid @7 @8"/>'
        '<v:f eqn="mid @6 @7"/><v:f eqn="sum @6 0 @5"/>'
        '</v:formulas>'
        '<v:path textpathok="t" o:connecttype="custom" '
        'o:connectlocs="@9,0;@10,10800;@11,21600;@12,10800" '
        'o:connectangles="270,180,90,0"/>'
        '<v:textpath on="t" fitshape="t"/>'
        '<v:handles><v:h position="#0,bottomRight" xrange="6629,14971"/></v:handles>'
        '<o:lock v:ext="edit" text="t" shapetype="t"/>'
        '</v:shapetype>'
        '<v:shape id="%s" o:spid="%s" type="#_x0000_t136" '
        'style="position:absolute;margin-left:0;margin-top:0;width:%.2fpt;height:%.2fpt;'
        'rotation:315;z-index:-251658752;mso-position-horizontal:center;'
        'mso-position-horizontal-relative:margin;mso-position-vertical:center;'
        'mso-position-vertical-relative:margin" o:allowincell="f" '
        'fillcolor="#d8d8d8" stroked="f">'
        '<v:fill opacity=".5"/>'
        '<v:textpath style="font-family:&quot;宋体&quot;;font-size:1pt" '
        'string="%s"/>'
        '<w10:wrap anchorx="margin" anchory="margin"/>'
        '</v:shape>'
        '</w:pict>'
    ) % (_NS, shape_id, spid, width_pt, height_pt, escaped)


def _shape_size_pt(section):
    """按该节正文宽度取水印形状尺寸（A4 + 2.5cm 边距时约 416×208pt）。"""
    try:
        usable = float(section.page_width - section.left_margin - section.right_margin)
        width = max(120.0, usable / 12700.0 * 0.92)   # 1pt = 12700 EMU
        return width, width * 0.5
    except Exception:                                  # noqa: BLE001
        return 415.95, 207.95


def apply_watermark(doc, text):
    """给 `doc` 的每一节页眉加同一个文字水印；返回写过的页眉 part 数。

    - 空文字 = 什么都不做；
    - 共享的页眉（is_linked_to_previous）按 header part 去重，不会叠出两层；
    - 模板开了“首页不同 / 奇偶页不同”时，首页页眉与偶数页页眉也一起加。
    """
    text = normalize_watermark_text(text)
    if not text:
        return 0

    try:
        odd_even = bool(doc.settings.odd_and_even_pages_header_footer)
    except Exception:                                  # noqa: BLE001
        odd_even = False

    seen_parts = set()
    stamped = 0
    for section in doc.sections:
        targets = [section.header]
        try:
            if section.different_first_page_header_footer:
                targets.append(section.first_page_header)
        except Exception:                              # noqa: BLE001
            pass
        if odd_even:
            try:
                targets.append(section.even_page_header)
            except Exception:                          # noqa: BLE001
                pass

        for hf in targets:
            part = hf.part                               # 解析继承关系后的真实 part
            key = str(part.partname)
            if key in seen_parts:
                continue
            seen_parts.add(key)
            stamped += 1
            paragraphs = hf.paragraphs
            p = paragraphs[0] if paragraphs else hf.add_paragraph()
            width_pt, height_pt = _shape_size_pt(section)
            run = p.add_run()
            run._r.append(parse_xml(
                '<w:rPr %s><w:noProof/></w:rPr>' % _NS))
            run._r.append(parse_xml(
                watermark_pict_xml(text, width_pt, height_pt, shape_no=stamped)))
    return stamped
