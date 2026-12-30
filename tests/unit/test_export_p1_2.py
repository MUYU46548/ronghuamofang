# -*- coding: utf-8 -*-
"""P1-2 导出前硬闸门（2026-12-30）判据。

覆盖：
  1. markdown 星号 / 章末标记 → error；空标题 / 软换行 / 重复空段 → warning；
  2. 数字与引文一致（“四个字”vs 五字引文）→ error，一致不误报；
  3. 成品 docx strict 体检：数字/字母被中文字体吃掉 → error；混排 run 未拆 → error；
     修复后再检通过；
  4. 导出回执：docx/md sha256 + 闸门结果写盘，data/state 留最近一份。
"""
import hashlib
import io
import json
import sys
import tempfile
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

PASS, FAIL = [], []

try:
    from docx import Document
    HAS_DOCX = True
except Exception:                                              # noqa: BLE001
    HAS_DOCX = False


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  → " + str(detail)[:240]) if detail else ""))


def main():
    from utils.export_check import (check_merged_md, check_docx_output,
                                    build_export_receipt, write_export_receipt)
    from utils import docx_punct as dp

    print("=== 1. 结构残留 / 数字与引文 ===")
    errs, warns = check_merged_md("## 第1章 起风\n\n他推门进来，屋里很静。\n")
    check("干净稿无数值/残留硬错", not any(
        ("结构残留" in e or "章末残留" in e or "数字与引文" in e) for e in errs), errs)
    errs, _ = check_merged_md("## 第1章 起风\n\n他说**好**。\n")
    check("markdown 星号 → 结构残留 error",
          any("结构残留" in e and "星号" in e for e in errs), errs)
    errs, _ = check_merged_md("## 第1章 起风\n\n故事结束。\n\n（第二章完）\n")
    check("章末标记 → 章末残留 error",
          any("章末残留" in e for e in errs), errs)
    errs, warns = check_merged_md("## 第1章 起风\n\n##\n\n第一行没有句号\n第二行紧跟\n\n\n\n尾句。\n")
    check("空标题/软换行/重复空段 → warnings（不误当硬错）",
          any("空标题" in w for w in warns)
          and any("段内软换行" in w for w in warns)
          and any("重复空段" in w for w in warns), warns)
    errs, _ = check_merged_md("## 第1章 起风\n\n他说这四个字：“无名的网格”。\n")
    check("四个字 vs 五字引文 → 数字与引文不一致 error",
          any("数字与引文不一致" in e and "五个字" in e or "是 5 字" in e for e in errs), errs)
    errs, _ = check_merged_md("## 第1章 起风\n\n他说这五个字：“无名的网格”。\n")
    check("五个字 vs 五字引文 → 不误报",
          not any("数字与引文不一致" in e for e in errs), errs)

    if not HAS_DOCX:
        print("  [SKIP] 环境缺 python-docx，docx strict/回执测试未执行")
    else:
        print("=== 2. 成品 docx strict 字体体检 ===")
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            p = tmp / "latin_cjk.docx"
            doc = Document()
            par = doc.add_paragraph()
            run = par.add_run("他说2026年")
            dp.write_cjk_rfonts(run._element.get_or_add_rPr(), "宋体")
            doc.save(str(p))
            errs, _ = check_docx_output(p)
            check("数字/字母被中文字体吃掉 → 成品 gate error",
                  any("数字/字母字体" in e for e in errs), errs)
            dp.normalize_docx_file(str(p), out=str(p))
            errs2, _ = check_docx_output(p)
            check("修复后 strict 体检通过（无该 error）",
                  not any("数字/字母字体" in e for e in errs2), errs2)

            p2 = tmp / "mixed_punct.docx"
            doc2 = Document()
            par2 = doc2.add_paragraph()
            r2 = par2.add_run("他说——“好。”")
            dp.write_cjk_rfonts(r2._element.get_or_add_rPr(), "宋体")
            doc2.save(str(p2))
            errs3, _ = check_docx_output(p2)
            check("混排标点 run 未拆 → 成品 gate error",
                  any("成品字体混排" in e or "成品标点字体" in e for e in errs3), errs3)
            dp.normalize_docx_file(str(p2), out=str(p2))
            errs4, _ = check_docx_output(p2)
            check("修复后混排检查通过", not any("成品字体混排" in e for e in errs4), errs4)

        print("=== 3. 导出回执哈希 ===")
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            out_dir = root / "output"
            out_dir.mkdir()
            fp = out_dir / "书_完整版.docx"
            fp.write_bytes(b"PK fake docx bytes")
            md_text = "## 第1章\n\n正文。\n"
            rec = build_export_receipt("书", fp, md_text=md_text, errors=[],
                                       warnings=["w1"], extra={"chapters": 1})
            rp = write_export_receipt(root, rec)
            check("回执写到 output/<书名>_导出回执.json",
                  rp.is_file() and rp.name == "书_导出回执.json", rp)
            check("回执 sha256 = 产物实际 sha256",
                  rec["docx"]["sha256"] == hashlib.sha256(fp.read_bytes()).hexdigest()
                  and rec["md"]["sha256"] == hashlib.sha256(md_text.encode()).hexdigest(),
                  rec)
            check("回执记闸门结果（ok/errors/warnings）与 chapters",
                  rec["gate"]["ok"] is True and rec["gate"]["warnings"] == ["w1"]
                  and rec.get("chapters") == 1, rec)
            jd = json.loads(rp.read_text(encoding="utf-8"))
            check("回执是合法 JSON", jd.get("docx", {}).get("sha256") == rec["docx"]["sha256"])
            check("data/state/export_receipt.json 留最近一份",
                  (root / "data" / "state" / "export_receipt.json").is_file())
            rec_bad = build_export_receipt("书", fp, md_text=md_text,
                                           errors=["拦下 X"])
            check("有 error 时 gate.ok=false", rec_bad["gate"]["ok"] is False, rec_bad["gate"])

    print()
    print("test_export_p1_2: %d passed, %d failed" % (len(PASS), len(FAIL)))
    raise SystemExit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
