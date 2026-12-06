# -*- coding: utf-8 -*-
"""把**已经生成的** .docx 洗一遍中文标点：形态 + 字体（确定性、幂等、零 LLM 成本）。

## 它补的是哪一段空档（2026-12-06，《无名的网格》取证）

`utils/text_norm` 洗的是**写正文的入口**（章文件、合并前的 book.md），
`stage7_convert` 只洗它**自己刚生成的那一份** docx。于是作者在 Word 里手改过的稿、
外部来的稿、以及修复前生成的老稿，两条路都覆盖不到。实测那本稿子：

- 半角双引号 **660** 个、半角单引号 **18** 个 —— 就是作者说的“引号不是中文字体”
  （半角 `"` 是 ASCII，Word 按 ascii 字体排，视觉上是一根直杠）
- 直角引号 **138 对** —— 两章整段拿它当对话引号（项目硬纪律：中文引号是“”‘’）
- 破折号 **276** 组 `——`、省略号 **8** 组 `……` —— 字符全对，但所在 run 上
  **没有任何字体槽位**，Word 按 ascii 字体（Times New Roman）渲染

## 两层处理，缺一不可

1. **形态**：段落文本**整段**过 `text_norm.normalize_chinese_punctuation_with_counts`
   （规则只保留这一份实现），再把结果按字符对齐回各个 run。必须整段算配对 ——
   Word 常把 `"` 拆成独立 run，按 run 配对会把 `"甲" 乙 "丙"` 判成两对或零对。
   对齐用 `difflib`：归一化会改长度（`—`→`——`、`...`→`……` 都是加长），
   按位置硬贴会错位。
2. **字体**：U+2014 / U+201C / U+201D / U+2018 / U+2019 / U+2026 在 Word 里是
   “歧义字符”，**默认按 ascii（西文）字体渲染**。样式里 eastAsia=宋体、
   ascii=Times New Roman，于是汉字是宋体、标点是 TNR —— 这就是作者看到的
   “破折号/引号/省略号没走中文字体”。修法与 `stage7_convert._apply_cjk_font`
   同义（那边的注释记着同一条根因）：把标点所在 run 的 ascii/hAnsi/eastAsia/cs
   四处都写上**该段样式自己声明的**中文字体，再加 `hint=eastAsia`。
   混排 run 会被拆开，西文（`K-7703`、`0.3秒`）一个都不牵连。

## 判据（`tests/unit/test_docx_punct.py` 锁住）

- **幂等**：第二次跑 `report.changed` 为 False，且不写盘（不刷 mtime）。
- **只动标点**：段落文本除上述字符外逐字不变。
- **标题空格不动**：`第N章 深红` 的空格是版式 → 走 `strip_cjk_space=False`。
- **不配平的段落不猜**：进 `report.warnings` 交给人 —— 宁可留脏，不可造错。
"""
import difflib
import re
import sys
from pathlib import Path

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

from utils.text_norm import CJK, normalize_chinese_punctuation_with_counts

#: Word 里“歧义字符”：不显式指到中文字体就会被 ascii 字体吃掉
PUNCT_NEEDS_CJK = "\u2014\u2013\u2015\u201c\u201d\u2018\u2019\u2026\u00b7"
#: 实在读不到样式声明时的兜底（模板正文是宋体）
DEFAULT_CJK_FONT = "宋体"
#: 汉字-汉字之间的单个 ASCII 连字符：可能是编号（`乙字七十三-零九`），
#: 但 text_norm 的破折号规则会把它改成 `——`。只告警，不改规则（规则是唯一实现）。
_SUSPECT_HYPHEN = re.compile("[%s]-[%s]" % (CJK, CJK))

_XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"


class Report:
    """一次清洗的结果（同时可用于 `--check` 判脏）。"""

    def __init__(self):
        self.path_in = ""
        self.path_out = ""
        self.paragraphs = 0
        self.changed_paragraphs = 0
        self.counts = {}          # text_norm 的各类替换计数
        self.runs_fonted = 0      # 补了中文字体的 run 数
        self.runs_split = 0       # 被拆开的混排 run 数
        self.warnings = []
        self.samples = []         # [(段号, 原文, 新文)]，给人眼复核用
        self.residual = {}        # 清洗后仍残留的坏字符
        self.changed = False
        self.saved = False

    def bump(self, counts):
        for k, v in (counts or {}).items():
            if v:
                self.counts[k] = self.counts.get(k, 0) + v

    def summary(self):
        lines = ["段落 %d，改写 %d 段" % (self.paragraphs, self.changed_paragraphs)]
        if self.counts:
            order = ["cjk_bracket_quote", "ascii_double_quote", "ascii_single_quote",
                     "dash", "ellipsis_dots", "ellipsis_single", "halfwidth_punct",
                     "paren_cjk", "repeat_punct", "zero_width", "cjk_space"]
            label = {"cjk_bracket_quote": "直角引号→“”",
                     "ascii_double_quote": '半角"→“”',
                     "ascii_single_quote": "半角'→‘’",
                     "dash": "破折号→——",
                     "ellipsis_dots": "点号→……",
                     "ellipsis_single": "单省略号→……",
                     "halfwidth_punct": "半角标点→全角",
                     "paren_cjk": "中文括号→（）",
                     "repeat_punct": "重复标点折叠",
                     "zero_width": "零宽字符清除",
                     "cjk_space": "汉字间空格清除"}
            shown = [k for k in order if self.counts.get(k)]
            shown += [k for k in self.counts if k not in order]
            parts = ["%s %d" % (label.get(k, k), self.counts[k]) for k in shown]
            lines.append("形态：" + "，".join(parts))
        if self.runs_fonted or self.runs_split:
            lines.append("字体：%d 个 run 指定中文字体，%d 个混排 run 拆开"
                         % (self.runs_fonted, self.runs_split))
        if self.residual:
            lines.append("残留：" + "，".join("%s %d" % (k, v)
                                              for k, v in sorted(self.residual.items())))
        for w in self.warnings:
            lines.append("⚠ " + w)
        return "\n".join(lines)


# ---------------------------------------------------------------- 样式字体

def style_eastasia_map(doc):
    """styleId → eastAsia 字体名（沿 basedOn 链向上取第一个声明过的）。

    与 `stage7_convert._style_font_map` 同义。模板里三套字体并存（正文宋体、
    章标题黑体、引用楷体），硬编码宋体会把其它样式一起刷错 —— 所以这里只读
    模板**自己**声明的字体。读不到就是 None，调用方回退成段落的兜底字体。
    """
    raw, based = {}, {}
    for st in doc.styles:
        el = st.element
        sid = el.get(qn("w:styleId"))
        if not sid:
            continue
        f = None
        rpr = el.find(qn("w:rPr"))
        if rpr is not None:
            rf = rpr.find(qn("w:rFonts"))
            if rf is not None:
                f = rf.get(qn("w:eastAsia"))
        raw[sid] = f
        b = el.find(qn("w:basedOn"))
        based[sid] = b.get(qn("w:val")) if b is not None else None

    memo = {}

    def resolve(sid, depth=0):
        if not sid or depth > 8 or sid not in raw:
            return None
        if sid in memo:
            return memo[sid]
        f = raw.get(sid) or resolve(based.get(sid), depth + 1)
        memo[sid] = f
        return f

    return {sid: resolve(sid) for sid in raw}


def document_default_font(doc):
    """docDefaults 里的 eastAsia（样式全都声不出来的最后兜底）。"""
    try:
        el = doc.styles.element
        dd = el.find(qn("w:docDefaults"))
        if dd is not None:
            rpr = dd.find(qn("w:rPrDefault"))
            if rpr is not None:
                rpr = rpr.find(qn("w:rPr"))
                if rpr is not None:
                    rf = rpr.find(qn("w:rFonts"))
                    if rf is not None:
                        return rf.get(qn("w:eastAsia"))
    except Exception:                                        # noqa: BLE001
        pass
    return None


def _sid(el, *path):
    node = el
    for tag in path:
        node = node.find(qn(tag)) if node is not None else None
    return node.get(qn("w:val")) if node is not None else None


# ---------------------------------------------------------------- run 级操作

def _set_cjk_font(run_el, font):
    """把 run 的 ascii/hAnsi/eastAsia/cs 四处都写成中文字体，加 hint=eastAsia。

    返回是否真的改动（幂等判断靠它）。
    """
    if not font:
        return False
    rpr = run_el.find(qn("w:rPr"))
    if rpr is None:
        rpr = OxmlElement("w:rPr")
        run_el.insert(0, rpr)
    rf = rpr.find(qn("w:rFonts"))
    want = {"ascii": font, "hAnsi": font, "eastAsia": font, "cs": font,
            "hint": "eastAsia"}
    changed = False
    if rf is None:
        rf = OxmlElement("w:rFonts")
        rstyle = rpr.find(qn("w:rStyle"))
        if rstyle is not None:
            rstyle.addnext(rf)          # rPr 子元素有顺序：rStyle 之后
        else:
            rpr.insert(0, rf)
        changed = True
    for attr in ("asciiTheme", "hAnsiTheme", "eastAsiaTheme", "cstheme"):
        if rf.get(qn("w:" + attr)) is not None:
            del rf.attrib[qn("w:" + attr)]      # 主题属性与显式字体互斥
            changed = True
    for attr, val in want.items():
        if rf.get(qn("w:" + attr)) != val:
            rf.set(qn("w:" + attr), val)
            changed = True
    return changed


def _segmentize(text):
    """按“要不要中文字体”切成 [(文本, 是否标点), ...]。"""
    segs = []
    cur = ""
    flag = text[0] in PUNCT_NEEDS_CJK
    for ch in text:
        f = ch in PUNCT_NEEDS_CJK
        if f == flag:
            cur += ch
        else:
            if cur:
                segs.append((cur, flag))
            cur, flag = ch, f
    if cur:
        segs.append((cur, flag))
    return segs


def _split_run(run_el, segments, font, report):
    """把混排 run 拆成若干段，标点段单独带上中文字体。"""
    from copy import deepcopy
    parent = run_el.getparent()
    idx = parent.index(run_el)
    made = []
    for k, (text, is_punct) in enumerate(segments):
        new = deepcopy(run_el)
        for child in list(new):
            if child.tag == qn("w:rPr"):
                continue
            if child.tag == qn("w:lastRenderedPageBreak") and k == 0:
                continue        # 分页提示只留第一段，复制没意义
            new.remove(child)
        t = OxmlElement("w:t")
        t.text = text
        t.set(_XML_SPACE, "preserve")
        new.append(t)
        if is_punct and _set_cjk_font(new, font):
            report.runs_fonted += 1
            report.changed = True
        made.append(new)
    for k, el in enumerate(made):
        parent.insert(idx + k, el)
    parent.remove(run_el)
    report.runs_split += 1
    report.changed = True


def fix_runs_font(p_el, doc, font_map, fallback, report, override=None):
    """给段落里含歧义标点的 run 补中文字体（混排则拆开）。

    `override` 给定时**整篇强制**用它（`--font`），不再看样式声明。
    """
    para_sid = _sid(p_el, "w:pPr", "w:pStyle")
    para_font = override or font_map.get(para_sid) or fallback
    for run in list(p_el.iter(qn("w:r"))):
        ts = run.findall(qn("w:t"))
        if not ts:
            continue
        txt = "".join(t.text or "" for t in ts)
        if not any(c in PUNCT_NEEDS_CJK for c in txt):
            continue
        run_sid = _sid(run, "w:rPr", "w:rStyle")
        font = (override or font_map.get(run_sid) or para_font) if run_sid else para_font
        if len(ts) == 1 and all(c in PUNCT_NEEDS_CJK for c in txt):
            if _set_cjk_font(run, font):
                report.runs_fonted += 1
                report.changed = True
            continue
        if len(ts) > 1:
            # 多个 w:t 的 run 不拆（拆了结构变复杂），只在整段都是标点时补字体
            report.warnings.append(
                "run 内有多个文本节点，未拆分（%r）" % txt[:24])
            if all(c in PUNCT_NEEDS_CJK for c in txt) and _set_cjk_font(run, font):
                report.runs_fonted += 1
                report.changed = True
            continue
        _split_run(run, _segmentize(txt), font, report)


# ---------------------------------------------------------------- 段落文本

def paragraph_text(p_el):
    """取段落文本 + 每个字符的来源节点（run 里的 w:t；br/tab 记 None）。

    与 `python-docx` 的 `Paragraph.text` 语义对齐（br/cr→换行、tab→制表符），
    区别是要留下“这个字符属于哪个 w:t”的映射，供改写回填。
    """
    chars, owners = [], []
    for el in p_el.iter():
        tag = el.tag
        if tag == qn("w:t"):
            s = el.text or ""
            chars.append(s)
            owners.extend([el] * len(s))
        elif tag in (qn("w:br"), qn("w:cr")):
            if el.getparent() is not None and el.getparent().tag == qn("w:r"):
                chars.append("\n")
                owners.append(None)
        elif tag == qn("w:tab"):
            if el.getparent() is not None and el.getparent().tag == qn("w:r"):
                chars.append("\t")
                owners.append(None)
    return "".join(chars), owners


def apply_text_edits(text, new_text, owners):
    """把 `text → new_text` 的差异按字符归属写回各个 w:t。返回是否有变化。"""
    if new_text == text:
        return False
    pieces = []                      # [(owner, 文本片段)]
    sm = difflib.SequenceMatcher(None, text, new_text, autojunk=False)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            k = i1
            while k < i2:
                o = owners[k]
                m = k
                while m < i2 and owners[m] is o:
                    m += 1
                pieces.append((o, text[k:m]))
                k = m
        else:
            rep = new_text[j1:j2]
            if not rep:
                continue
            o = owners[i1] if i1 < len(owners) else (owners[-1] if owners else None)
            pieces.append((o, rep))
    # 同一节点可能被拆成多片（中间夹着被删字符），按节点合并、保持出现顺序
    merged = []
    for o, seg in pieces:
        if o is None:
            continue
        if merged and merged[-1][0] is o:
            merged[-1][1].append(seg)
        else:
            merged.append((o, [seg]))
    touched = set()
    for o, segs in merged:
        o.text = "".join(segs)
        o.set(_XML_SPACE, "preserve")
        touched.add(o)
    # 原本有字、这次一个字都没分到的节点清空（例如整段被替换）
    for o in set(owners):
        if o is not None and o not in touched:
            if (o.text or "") != "":
                o.text = ""
    return True


def _change_window(a, b, width=26):
    """取“第一处差异”前后的窗口，别拿段落开头糊弄人（长段落改了哪完全看不出来）。"""
    n = min(len(a), len(b))
    i = 0
    while i < n and a[i] == b[i]:
        i += 1
    lo = max(0, i - width)
    ha, hb = min(len(a), i + width), min(len(b), i + width)
    left = "…" if lo else ""
    return (left + a[lo:ha] + ("…" if ha < len(a) else ""),
            left + b[lo:hb] + ("…" if hb < len(b) else ""))


def _quote_balance(text):
    """段落引号是否配平；返回提醒话术或空串。"""
    dq = text.count("\u201c") - text.count("\u201d")
    sq = text.count("\u2018") - text.count("\u2019")
    if dq or sq:
        return "引号不配平（双 %+d / 单 %+d）：%s" % (dq, sq, text[:40].replace("\n", " "))
    return ""


# ---------------------------------------------------------------- 主流程

def normalize_document(doc, font=None, report=None, fix_font=True):
    """就地清洗一个已打开的 Document（不落盘）。返回 Report。"""
    report = report or Report()
    font_map = style_eastasia_map(doc)
    fallback = document_default_font(doc) or DEFAULT_CJK_FONT

    for idx, p_el in enumerate(doc.element.body.iter(qn("w:p"))):
        report.paragraphs += 1
        text, owners = paragraph_text(p_el)
        if not text.strip():
            continue
        new_text, counts = normalize_chinese_punctuation_with_counts(
            text, strip_cjk_space=False)      # 标题里的空格是版式，不删
        if new_text != text:
            apply_text_edits(text, new_text, owners)
            report.changed_paragraphs += 1
            report.changed = True
            report.bump(counts)
            if len(report.samples) < 12:
                before, after = _change_window(text, new_text)
                report.samples.append((idx, before, after))
            # 编号里的连字符被判成破折号：规则这么定的，但成品里是语义错误，
            # 必须让人看一眼（不是静默改掉）
            if _SUSPECT_HYPHEN.search(text) and "——" in new_text \
                    and _SUSPECT_HYPHEN.search(new_text) is None:
                report.warnings.append(
                    "疑似把编号里的连字符改成破折号：%s" % text[:40].replace("\n", " "))
        warn = _quote_balance(new_text)
        if warn:
            report.warnings.append(warn)
        if fix_font:
            fix_runs_font(p_el, doc, font_map, fallback, report, override=font)

    # 残留体检（清洗后仍不该出现的字符）
    rest = "\n".join(p.text for p in doc.paragraphs)
    for key, ch in (("半角双引号", '"'), ("半角单引号", "'")):
        n = rest.count(ch)
        if n:
            report.residual[key] = n
            report.warnings.append(
                "残留 %d 个%s（配不上对，未硬转 —— 请人工看一眼）" % (n, key))
    return report


def normalize_docx_file(src, out=None, font=None, dry_run=False, fix_font=True):
    """清洗一个 docx 文件。返回 Report（`report.changed` 为 False 时不写盘）。"""
    src = Path(src)
    report = Report()
    report.path_in = str(src)
    doc = Document(str(src))
    normalize_document(doc, font=font, report=report, fix_font=fix_font)
    report.path_out = str(Path(out) if out else src)
    if report.changed and not dry_run:
        doc.save(report.path_out)
        report.saved = True
    return report


def main(argv=None):
    import argparse
    from utils.console import ensure_utf8_stdout
    ensure_utf8_stdout()
    ap = argparse.ArgumentParser(
        description="洗一个已生成的 .docx 的中文标点（形态 + 中文字体）")
    ap.add_argument("docx", help="要处理的 .docx 路径")
    ap.add_argument("-o", "--out", help="输出路径（默认同目录 <名>（标点修订）.docx）")
    ap.add_argument("--font", help="强制指定中文字体（默认按样式声明，兜底宋体）")
    ap.add_argument("--no-font", action="store_true", help="只洗形态，不碰字体")
    ap.add_argument("--check", action="store_true",
                    help="只体检不写盘；有需要修的地方退出码 1（可挂门禁）")
    ap.add_argument("--show-changes", action="store_true",
                    help="打印被改写的段落样例（最多 12 段）")
    args = ap.parse_args(argv)

    src = Path(args.docx)
    if not src.exists():
        print("找不到文件：%s" % src)
        return 2
    out = Path(args.out) if args.out else src.with_name("%s（标点修订）%s"
                                                        % (src.stem, src.suffix))
    report = normalize_docx_file(src, out=out, font=args.font,
                                 dry_run=args.check, fix_font=not args.no_font)
    print("[docx-punct] %s" % src)
    print(report.summary())
    if args.show_changes and report.samples:
        print("--- 改写样例（段号按 XML 顺序，含目录域内的段落）---")
        for idx, before, after in report.samples:
            print("#%-5d 改前：%s" % (idx, before))
            print("      改后：%s" % after)
    if args.check:
        print("[docx-punct] 体检模式，未写盘。%s"
              % ("需要修。" if report.changed else "干净。"))
        return 1 if report.changed else 0
    if not report.changed:
        print("[docx-punct] 无需改动，未写盘。")
        return 0
    print("[docx-punct] 已写出：%s" % out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
