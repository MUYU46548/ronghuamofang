# -*- coding: utf-8 -*-
"""导出前闸门：标点形态 / 错字用字 / 重复段（OB35 P1，2026-12-29）。

锁五件事：
1. 干净合并稿不被标点/错字检查误伤；
2. 不成对书名号 → error（标点形态）；
3. 连续重复标点 → error（标点形态）；
4. 常见错字“自已” → error（错字/用字）；
5. 重复段 / 重复句只进 warnings（沿用 consistency_lint 口径）。

用法：python tests/unit/test_export_gate_checks.py
"""
import io
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from utils.export_check import check_merged_md                  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           "  -> " + str(detail)[:200] if detail else ""))


def errs_of(text):
    errs, warns = check_merged_md(text)
    return errs, warns


def case_clean():
    errs, warns = errs_of("## 第1章 起风\n\n他推门进来，屋里很静。\n")
    check("干净稿无标点/错字错误",
          not any(("标点形态" in e) or ("错字/用字" in e) for e in errs), errs)
    check("干净稿无重复段/句告警",
          not any(("重复段" in w) or ("重复句" in w) for w in warns), warns)


def case_punct():
    errs, _ = errs_of("## 第1章 起风\n\n他翻开《旧书，读了很久。\n")
    check("不成对书名号 → 标点形态 error",
          any("标点形态" in e for e in errs), errs)
    errs, _ = errs_of("## 第1章 起风\n\n他走了，，然后停下。\n")
    check("连续重复标点 → 标点形态 error",
          any("标点形态" in e for e in errs), errs)


def case_typo():
    errs, _ = errs_of("## 第1章 起风\n\n他自已走了。\n")
    check("错字“自已” → 错字/用字 error",
          any("错字/用字" in e and "自已" in e for e in errs), errs)


def case_repeat():
    para = "这句话在书里出现了两次，而且它足够长到能触发重复段检查。"
    errs, warns = errs_of("## 第1章 起风\n\n%s\n\n%s\n" % (para, para))
    check("重复段 → 只进 warnings", any("重复段" in w for w in warns), warns)
    check("重复段不是硬错", not any("重复段" in e for e in errs), errs)
    sent = "他记得那天风很大，记得灯一盏一盏熄灭。"
    errs, warns = errs_of("## 第1章 起风\n\n%s%s\n" % (sent, sent))
    check("重复句 → 只进 warnings", any("重复句" in w for w in warns), warns)


def main():
    print("=" * 66)
    print("导出前闸门：标点形态 / 错字用字 / 重复")
    print("=" * 66)
    for fn in (case_clean, case_punct, case_typo, case_repeat):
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
