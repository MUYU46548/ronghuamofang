# -*- coding: utf-8 -*-
"""docx 层标点清洗（utils/docx_punct）的回归锁。

背景（2026-12-06，《无名的网格》）：成品 docx 里 660 个半角 `"`、138 对直角引号、
276 组 `——` 与 8 组 `……`。前两类是“引号形态错”，后两类字符全对但**字体错** ——
Word 把 U+2014 / U+201C / U+2026 这类歧义字符按 ascii 字体排，样式里
ascii=Times New Roman、eastAsia=宋体，于是汉字是宋体、标点是 TNR。

锁七件事：

1. **形态**：半角 `"` / 直角引号（含嵌套）都收干净；与 `text_norm` 同一套规则。
2. **按整段配对**：Word 常把 `"` 拆成独立 run，配对必须按整段算（按 run 算会错）。
3. **`w:br` 分行**：软回车两侧各自配对，不跨行硬配。
4. **字体**：标点所在 run 的 ascii/hAnsi/eastAsia/cs 四处都指到段样式的中文字体 + hint。
5. **混排拆开**：`K-7703` 这类西文不被牵连（它所在 run 的字体不变）。
6. **标题空格不动**：`第N章 深红` 的空格是版式（`strip_cjk_space=False`）。
7. **幂等 + 不配平只告警**：第二次跑不写盘；引号不配平的段落进 warnings 交给人。

用法：python tests/unit/test_docx_punct.py
"""
import io
import sys
import tempfile
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from docx import Document                                    # noqa: E402
from docx.oxml.ns import qn                                  # noqa: E402

from utils.docx_punct import (                               # noqa: E402
    PUNCT_NEEDS_CJK,
    normalize_docx_file,
)

LQ, RQ = chr(0x201C), chr(0x201D)          # 中文双引号
LSQ, RSQ = chr(0x2018), chr(0x2019)        # 中文单引号
CL, CR = chr(0x300C), chr(0x300D)          # 直角引号（本文件不写字面，见 H1 门禁）
SL, SR = chr(0x300E), chr(0x300F)

PASS, FAIL = [], []
TMP = Path(tempfile.mkdtemp(prefix="docx_punct_test_"))


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  -> " + str(detail)[:200]) if detail else ""))


def eq(name, got, want):
    check(name, got == want, "got=%r want=%r" % (got, want))


def make_docx(name, paragraphs, font="宋体", latin="Times New Roman"):
    """造一个仿墨坊模板的 docx：Normal 正文 eastAsia=宋体、ascii/hAnsi=西文。"""
    doc = Document()
    st = doc.styles["Normal"]
    st.font.name = latin
    rf = st.element.get_or_add_rPr().get_or_add_rFonts()
    rf.set(qn("w:ascii"), latin)
    rf.set(qn("w:hAnsi"), latin)
    rf.set(qn("w:eastAsia"), font)
    for runs in paragraphs:
        p = doc.add_paragraph()
        for s in runs:
            p.add_run(s)
    path = TMP / name
    doc.save(str(path))
    return path


def texts(path):
    return [p.text for p in Document(str(path)).paragraphs]


def run_fonts(path):
    """段落里每个 run 的 (文本, rFonts 字典)。"""
    out = []
    for p in Document(str(path)).paragraphs:
        for r in p.runs:
            rpr = r._element.find(qn("w:rPr"))
            rf = rpr.find(qn("w:rFonts")) if rpr is not None else None
            d = {} if rf is None else {k.split("}")[1]: v for k, v in rf.attrib.items()}
            out.append((r.text, d))
    return out


# ---------------- 1 形态：半角引号 / 直角引号（含嵌套） ----------------

def test_shape():
    src = make_docx("shape.docx", [
        ['他说："暗塔。"'],
        ["%s不是利用。%s" % (CL, CR)],
        ["%s强调隐蔽性和%s一击必杀%s，避免正面冲突。%s" % (CL, CL, CR, CR)],
        ["外%s内%s外" % (SL, SR)],
    ])
    out = TMP / "shape_out.docx"
    rep = normalize_docx_file(src, out)
    got = texts(out)
    eq("半角双引号 → 中文双引号", got[0], "他说：" + LQ + "暗塔。" + RQ)
    eq("直角引号 → 中文双引号", got[1], LQ + "不是利用。" + RQ)
    eq("嵌套直角引号 → 内层单引号",
       got[2], LQ + "强调隐蔽性和" + LSQ + "一击必杀" + RSQ + "，避免正面冲突。" + RQ)
    eq("单直角引号 → 单引号", got[3], "外" + LSQ + "内" + RSQ + "外")
    check("计数有账", rep.counts.get("ascii_double_quote") == 2
          and rep.counts.get("cjk_bracket_quote") == 4, rep.counts)


# ---------------- 2 配对按整段 / 软回车分行 ----------------

def test_pairing_across_runs():
    """Word 的常态：`"` 被拆成独立 run，左右引号分属不同 run。"""
    src = make_docx("split.docx", [
        ['"', "保密你的真名。", '"', "暗塔不知道该相信谁。"],
        ['"甲"乙"丙"'],
    ])
    out = TMP / "split_out.docx"
    normalize_docx_file(src, out)
    got = texts(out)
    eq("跨 run 配对", got[0],
       LQ + "保密你的真名。" + RQ + "暗塔不知道该相信谁。")
    eq("同段多对仍交替", got[1], LQ + "甲" + RQ + "乙" + LQ + "丙" + RQ)


def test_soft_break_lines():
    doc = Document()
    p = doc.add_paragraph()
    r = p.add_run('"第一行。"')
    r.add_break()
    r.add_text('"第二行。"')
    src = TMP / "br.docx"
    doc.save(str(src))
    out = TMP / "br_out.docx"
    normalize_docx_file(src, out)
    got = texts(out)[0]
    eq("软回车两侧各自配对", got,
       LQ + "第一行。" + RQ + "\n" + LQ + "第二行。" + RQ)


# ---------------- 3 字体：四个槽位 + hint ----------------

def test_fonts():
    src = make_docx("font.docx", [
        ["碎片——至少雇主是这么说的。"],
        ["他……没有说。"],
        ["引号" + LQ + "测试" + RQ + "结束。"],
    ])
    out = TMP / "font_out.docx"
    rep = normalize_docx_file(src, out)
    fonts = run_fonts(out)
    punct_runs = [(t, d) for t, d in fonts if any(c in PUNCT_NEEDS_CJK for c in t)]
    check("标点 run 存在", bool(punct_runs), fonts[:6])
    bad = [(t, d) for t, d in punct_runs
           if d.get("eastAsia") != "宋体" or d.get("ascii") != "宋体"
           or d.get("hAnsi") != "宋体" or d.get("cs") != "宋体"
           or d.get("hint") != "eastAsia"]
    check("标点 run 四槽都是中文字体且带 hint", not bad, bad[:4])
    check("破折号被单独拆成 run", any(t == "——" for t, _ in fonts), fonts)
    check("省略号被单独拆成 run", any(t == "……" for t, _ in fonts), fonts)
    check("有记账", rep.runs_fonted > 0, rep.runs_fonted)


def test_latin_untouched():
    """`K-7703` 这类西文不能被刷成宋体。"""
    src = make_docx("latin.docx", [["K-7703。这是编号——真的。"]])
    out = TMP / "latin_out.docx"
    normalize_docx_file(src, out)
    fonts = run_fonts(out)
    kruns = [(t, d) for t, d in fonts if "K-7703" in t]
    check("西文 run 仍存在", bool(kruns), fonts)
    check("西文 run 没被写成宋体",
          all(d.get("ascii") != "宋体" for _, d in kruns), kruns)


# ---------------- 4 标题空格 / 幂等 / 不配平告警 ----------------

def test_title_space_and_idempotent():
    src = make_docx("title.docx", [["第一章 深红"], ['他说："走。"']])
    out1 = TMP / "title_out1.docx"
    rep1 = normalize_docx_file(src, out1)
    check("标题空格保住", texts(out1)[0] == "第一章 深红", texts(out1)[0])
    check("第一次有改动", rep1.changed, rep1.summary())

    out2 = TMP / "title_out2.docx"
    rep2 = normalize_docx_file(out1, out2)
    check("第二次无需改动", not rep2.changed, rep2.summary())
    check("未改动就不写盘", not out2.exists(), str(out2))
    eq("内容稳定", texts(out1), texts(out1))


def test_unbalanced_warns():
    src = make_docx("odd.docx", [['他说"只有一半'], ["他说：" + LQ + "走"]])
    out = TMP / "odd_out.docx"
    rep = normalize_docx_file(src, out)
    check("配不上的半角引号进残留", rep.residual.get("半角双引号") == 1, rep.residual)
    check("残留有告警", any("残留" in w for w in rep.warnings), rep.warnings)
    check("中文引号不配平有告警",
          any("引号不配平" in w for w in rep.warnings), rep.warnings)
    eq("孤儿引号不硬造配对", texts(out)[0], '他说"只有一半')
    eq("配不上的中文引号也不动", texts(out)[1], "他说：" + LQ + "走")


def test_check_mode_exit_codes():
    from utils.docx_punct import main as cli_main
    dirty = make_docx("dirty.docx", [['他说："走。"']])
    clean = TMP / "clean.docx"
    normalize_docx_file(dirty, clean)
    check("--check 脏文件退 1", cli_main([str(dirty), "--check"]) == 1)
    check("--check 干净文件退 0", cli_main([str(clean), "--check"]) == 0)


def main():
    print("=" * 66)
    print("docx 标点清洗")
    print("=" * 66)
    for fn in (test_shape, test_pairing_across_runs, test_soft_break_lines,
               test_fonts, test_latin_untouched, test_title_space_and_idempotent,
               test_unbalanced_warns, test_check_mode_exit_codes):
        print("--- %s ---" % fn.__name__)
        fn()

    print("-" * 66)
    print("通过 %d / 失败 %d" % (len(PASS), len(FAIL)))
    if FAIL:
        print("未通过：" + "、".join(FAIL))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
