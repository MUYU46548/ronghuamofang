# -*- coding: utf-8 -*-
"""禁忌句/垃圾句拦截（OB35 终稿反馈 2026-12-19 用户注）回归锁。

锁五件事：
1. 用户点名的禁句都能命中；干净文本不误伤；“声音很平，像在…”同型命中；
2. 问题文本带位置（哪一章 / 第几行），不只说“有问题”；
3. 导出前检查 `check_merged_md` 命中禁句 → error（stage7 不出文件）；
4. 质量清单 `check_forbidden_phrases` 逐章命中 → 失败（不再只警告）；
5. stage4 / enhanced_chapter 任务书都接了禁句块；fake_client 语料不撞禁句。

专名纪律（S-15）：本文件只用通用片语，不写任何真实素材专名。
用法：python tests/unit/test_forbidden_phrases.py
"""
import io
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from utils import forbidden_phrases as fp                        # noqa: E402
from utils.export_check import check_merged_md                 # noqa: E402
import quality_checklist as qc                                 # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           "  -> " + str(detail)[:200] if detail else ""))


def case_hits():
    print("【1】用户点名的禁句都能命中，且带位置")
    for phrase in (
        "一下一下，很稳",
        "像水渗进沙子里",
        "白线在他脚边亮了一下，灭了",
        "喉咙发紧",
        "手指在土里抠紧",
        "磨得发白",
        "像在念一份与自己无关的公文",
        "训练是从站桩开始的",
    ):
        check("命中：" + phrase, bool(fp.find_hits("他开口了：" + phrase + "。")),
              fp.find_hits("他开口了：" + phrase + "。"))
    check("声音很平，像在…同型命中",
          bool(fp.find_hits("她的声音很平像在念文件。")),
          fp.find_hits("她的声音很平像在念文件。"))
    check("干净文本不误伤",
          not fp.find_hits("他推门进来，屋檐上的水线连成了串，屋里很静。"))
    q = fp.issues("第一行。\n他喉咙发紧。\n", "第3章")
    check("问题带章与行号", bool(q) and "第3章" in q[0] and "第 2 行" in q[0], q)
    block = fp.prompt_block()
    check("禁句块含“禁止套话”与条目",
          "禁止套话" in block and "磨得发白" in block, block[:120])


def case_export_gate():
    print("【2】导出前检查命中禁句 → error")
    clean = "## 第1章 起风\n\n他推门进来，屋里很静。\n"
    errs, _ = check_merged_md(clean)
    check("干净合并稿无禁忌句错误",
          not any("禁忌句" in e for e in errs), errs)
    bad = ("## 第1章 起风\n\n"
           "他开口的时候，声音很平，像在念一份与自己无关的公文。\n")
    errs, _ = check_merged_md(bad)
    check("导出前拦禁忌句", any("禁忌句" in e for e in errs), errs)


def case_quality_gate():
    print("【3】质量清单逐章命中禁句 → 失败")
    q = qc.check_forbidden_phrases("他喉咙发紧。", 3)
    check("质量清单拦禁忌句", bool(q) and any("禁忌句" in x for x in q), q)
    check("干净章节不误伤", not qc.check_forbidden_phrases("他推开门，屋里很静。", 3))


def case_wiring():
    print("【4】写作任务书接了禁句块；fake 语料不撞禁句")
    s4 = (ROOT / "scripts" / "stage4_writing.py").read_text(encoding="utf-8")
    check("stage4 writing_rules 注入禁句块", "_forbidden_block()" in s4)
    ec = (ROOT / "scripts" / "utils" / "enhanced_chapter.py").read_text(encoding="utf-8")
    check("enhanced_chapter 注入禁句块", "_forbidden_block()" in ec)
    from utils.fake_client import _BODY_CORPUS
    check("fake_client 语料不撞禁句", not fp.find_hits("".join(_BODY_CORPUS)))


def main():
    print("=" * 66)
    print("禁忌句/垃圾句拦截")
    print("=" * 66)
    for fn in (case_hits, case_export_gate, case_quality_gate, case_wiring):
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
