# -*- coding: utf-8 -*-
"""PDF 换库验收：pdfminer.six（MIT）已接管，PyMuPDF（AGPL）不再是打包依赖。

判据三条：
  P1 真能读：用作者的 PDF 走 read_source_text，汉字数与 PyMuPDF 一致
  P2 扫描件有降级：抽不出正文的 PDF 必须明确报"请 OCR"，不静默返回空
  P3 打包不带 AGPL：requirements.txt 里没有 pymupdf，且注释里写清为什么不能加回
用法：python tests/unit/test_pdf_engine.py
"""
import io
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  -> " + str(detail)[:220]) if detail else ""))


REQ = (ROOT / "requirements.txt").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "utils" / "style_profile.py").read_text(encoding="utf-8")
THIRD = (ROOT / "THIRD-PARTY.md").read_text(encoding="utf-8")


def hanzi(s):
    return sum(1 for ch in s if "\u4e00" <= ch <= "\u9fff")


def main():
    print("=== PDF 引擎：pdfminer.six (MIT) 接管，PyMuPDF (AGPL) 退出打包 ===")

    print("\n--- P3 打包依赖里不该再有 AGPL ---")
    # 只看真正会被 pip 安装的行（去掉注释）
    dep_lines = [ln for ln in REQ.splitlines()
                 if ln.strip() and not ln.strip().startswith("#")]
    dep_text = "\n".join(dep_lines).lower()
    check("P3a requirements.txt 的依赖行里没有 pymupdf",
          "pymupdf" not in dep_text, dep_text[:160])
    check("P3b pdfminer.six 在依赖行里（MIT，可随包分发）",
          "pdfminer" in dep_text, dep_text[:160])
    check("P3c 注释里写清了为什么不能把 PyMuPDF 加回",
          "AGPL" in REQ and ("分发" in REQ or "开源" in REQ))
    check("P3d THIRD-PARTY.md 不再把 PyMuPDF 列为依赖",
          "PyMuPDF (pymupdf)" not in THIRD)
    check("P3e THIRD-PARTY.md 收录 pdfminer.six 且标 MIT",
          "pdfminer.six" in THIRD and re.search(r"pdfminer\.six \|[^|]*\| \*\*MIT\*\*", THIRD)
          is not None)

    print("\n--- P1 代码路径：pdfminer 优先 ---")
    # 判据：pdfminer 的 import 出现在 PyMuPDF 之前（顺序判据）
    i_pm = SRC.find("from pdfminer.high_level import extract_text")
    i_fitz = SRC.find("import pymupdf as fitz")
    check("P1a 代码里 pdfminer 的 import 在 PyMuPDF 之前",
          0 < i_pm < i_fitz, "pdfminer@%s fitz@%s" % (i_pm, i_fitz))
    check("P1b 有'回落到 PyMuPDF'的显式注释（不是悄悄用）",
          "回落" in SRC)

    print("\n--- P1 真跑：用作者的 PDF 抽正文 ---")
    try:
        from utils.style_profile import read_source_text
    except Exception as e:                                    # noqa: BLE001
        check("P1c 能 import read_source_text", False, e)
        read_source_text = None

    real = Path(r"E:/图书馆/资源库/文字类/PDF版/光尘.pdf")
    if read_source_text and real.exists():
        ok, text, err = read_source_text(real)
        n = hanzi(text) if ok else 0
        check("P1c 真实 PDF（光尘.pdf）能读出来", ok, err)
        check("P1d 抽出的汉字数与 PyMuPDF 基线一致（29661）",
              n == 29661, "实测 %d" % n)
        # 用的是 pdfminer 而不是回落分支：pdfminer 不会带出开头那个装饰字母 I
        check("P1e 走的是 pdfminer 分支（开头无装饰字符）",
              ok and not text.lstrip().startswith("I光尘"),
              repr(text[:12]) if ok else err)
    else:
        print("  [SKIP] 找不到真实 PDF，跳过实读判据（%s）" % real)

    print("\n--- P2 扫描件：不许静默成空，也不许假装成篇 ---")
    scan = Path(r"E:/图书馆/资源库/扫描件/幻境设定集2025-上册.pdf")
    if read_source_text and scan.exists():
        ok2, text2, err2 = read_source_text(scan)
        n2 = hanzi(text2) if ok2 else 0
        # 扫描件的真相：能抽出少量字（封面/页眉/版权页），但远不够成篇。
        # 读取层不该猜原因（字数分不清扫描件 vs 短样本），**decompose 的
        # 1000 字门槛**才是管这件事的地方。所以这里验的是"链路上不会静默成功"。
        from utils.style_profile import decompose
        ok_d, msg_d, _prof = decompose(scan, root=".")
        check("P2a 扫描件走到 decompose 会被判失败（不会静默当成书）",
              ok_d is False, "decompose ok=%s msg=%s" % (ok_d, str(msg_d)[:120]))
        check("P2b 失败信息可执行（说清该怎么办）",
              ("OCR" in str(msg_d)) or ("另存" in str(msg_d)) or ("不足" in str(msg_d)),
              str(msg_d)[:160])
        print("      （读取层抽出 %d 汉字 / %d 字符；原因判定交给 decompose 的 1000 字门槛）"
              % (n2, len(text2) if ok2 else 0))
    else:
        print("  [SKIP] 找不到扫描件样本，跳过（%s）" % scan)

    print("\n--- 反向：把 pymupdf 加回依赖 → P3a 必须变红 ---")
    # 判据写成"解析出依赖名单再比对"，而不是 `'pymupdf' in 被我改动的那份文本`
    # —— 后者恒真（证的是"我加进去了"，不是"判据会红"）。
    def parse_deps(req_text):
        return [ln.strip().lower() for ln in req_text.splitlines()
                if ln.strip() and not ln.strip().startswith("#")]

    base = parse_deps(REQ)
    mutated_req = REQ.replace(
        "pdfminer.six==20260107",
        "pdfminer.six==20260107\npymupdf==2.1", 1)
    mutated = parse_deps(mutated_req)
    check("P3f 基线依赖名单里没有 pymupdf",
          not any(d.startswith("pymupdf") for d in base),
          [d for d in base if "pymupdf" in d])
    check("P3 反证：往依赖行塞 pymupdf → 名单里出现它（P3a 会变红）",
          any(d.startswith("pymupdf") for d in mutated),
          [d for d in mutated if "pymupdf" in d])

    print("\n" + "=" * 60)
    print("通过 %d / 失败 %d" % (len(PASS), len(FAIL)))
    if FAIL:
        print("未通过：" + "；".join(FAIL))
    print("=" * 60)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
