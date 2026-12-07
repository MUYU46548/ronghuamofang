# -*- coding: utf-8 -*-
"""作者改稿 → 写作模板：三节实测的可复算账（Q2 验收）。

## 这条闸管什么

问卷 `0-11-2-先做什么-20261207` 的 Q2 选“A. 做（先抽 3 条试点）”，
验收线原文：**“每条回灌规则必须能指回账本里的具体一条”**。

“账本”在这里不是某份 JSON（`rewrite_audit` 是**只读**的、不落任何账本文件 ——
上一轮我说“数据已经在账本里”是错的，本条用例就是为了让这句话不能再被乱说），
而是**可复算的样本 + 可复现的命令**：

    样本：E:/视频制作/项目/十一月月报_20261128/文案草稿_v1.md（AI 稿）
          E:/视频制作/项目/十一月月报_20261128/文案_定稿.md（作者定稿）
    命令：nfctl rewrite-audit --before ... --after ...
    模板：prompts/stage4_writing.md 的“五 / 六 / 七”三节

## 判据

1. 样本还在（不在就**明说跳过**，不假装通过 —— `docs/` 与外部目录都可能被搬走）；
2. 用真实样本复算出的三个数字，与模板里写的**逐一对上**
   （段数降幅、句长增幅、字数降幅）；
3. 模板三节都存在，且各自点名了自己的依据文件；
4. 模板**没把 n=1 写成铁律**（三节都必须是“倾向/尽量”语气，不许出现“必须”+数字）。

用法：python tests/e2e/test_stage4_from_author_edits.py
"""
import io
import re
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

SAMPLE_DIR = Path("E:/视频制作/项目/十一月月报_20261128")
BEFORE = SAMPLE_DIR / "文案草稿_v1.md"
AFTER = SAMPLE_DIR / "文案_定稿.md"
TEMPLATE = ROOT / "prompts" / "stage4_writing.md"
EVIDENCE = ROOT / "docs" / "agents" / "stage4-from-author-edits.md"

PASS, FAIL, SKIP = [], [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  → " + str(detail)[:220]) if detail else ""))


def skip(name, why):
    SKIP.append(name)
    print("  [SKIP] %s（%s）" % (name, why))


def main():
    from utils.prose_metrics import analyze

    print("=" * 66)
    print("  stage4 模板三节 ← 作者真实改稿（可复算）")
    print("=" * 66)

    print("\n【1】样本是否还在")
    if not (BEFORE.is_file() and AFTER.is_file()):
        skip("样本两稿", "目录不在：%s —— 判据无法复算，不假装通过" % SAMPLE_DIR)
        # 模板与证据文件仍要能查（它们随仓库走）
        before_m = after_m = None
    else:
        check("AI 初稿在", BEFORE.is_file(), str(BEFORE))
        check("作者定稿在", AFTER.is_file(), str(AFTER))
        before_m = analyze(BEFORE.read_text(encoding="utf-8"))
        after_m = analyze(AFTER.read_text(encoding="utf-8"))
        print("    实测：汉字 %d → %d · 段 %d → %d · 句均长 %.1f → %.1f · 短句占比 %.0f%% → %.0f%%"
              % (before_m["hanzi"], after_m["hanzi"],
                 before_m["paragraphs"], after_m["paragraphs"],
                 before_m["avg_sentence"], after_m["avg_sentence"],
                 before_m["short_sentence_ratio"] * 100,
                 after_m["short_sentence_ratio"] * 100))

    print("\n【2】模板三节存在")
    tpl = TEMPLATE.read_text(encoding="utf-8")
    for marker, name in (
        ("**五、别把叙述切成一串列表项。**", "规则五·别切列表项"),
        ("**六、句子可以长，别怕把话说完。**", "规则六·句子可以长"),
        ("**七、交稿前先自己砍掉三成，别等作者动刀。**", "规则七·先砍三成"),
    ):
        check("模板含“%s”" % name, marker in tpl, marker[:28])

    check("模板点名了依据（“一份真实稿”的两稿对比）",
          "AI 初稿" in tpl and "作者亲手改" in tpl, "")
    # ⚠️ 模板**不许**引用 `docs/`：docs 自 2026-12-02 起不进 Git，
    # 别人机器上不存在那份文件（AGENTS.md 的硬边界）。证据留在 docs 供本机查，
    # 但仓库契约（prompts/）不能依赖它。
    check("模板不引用 docs/ 路径（docs 不进 Git，别的机器上没有）",
          "docs/agents" not in tpl, "模板里出现了 docs/agents 引用")
    check("证据文件存在于本机（供复算，不随仓库分发）", EVIDENCE.is_file(), str(EVIDENCE))

    print("\n【3】模板里的数字必须与实测一致（每条指回样本）")
    if before_m and after_m:
        # 规则六：句长增幅（模板写 +32%）
        pct = (after_m["avg_sentence"] - before_m["avg_sentence"]) / before_m["avg_sentence"] * 100
        check("规则六的 +32%% 与实测对齐（实测 %+.0f%%）" % pct, 28 <= pct <= 36, round(pct, 1))
        check("规则六的句子确实变长", after_m["avg_sentence"] > before_m["avg_sentence"],
              (before_m["avg_sentence"], after_m["avg_sentence"]))
        check("规则六的短句占比确实降了",
              after_m["short_sentence_ratio"] < before_m["short_sentence_ratio"],
              (before_m["short_sentence_ratio"], after_m["short_sentence_ratio"]))

        # 规则五：段数大幅下降
        drop = (before_m["paragraphs"] - after_m["paragraphs"]) / float(before_m["paragraphs"]) * 100
        check("规则五的段数大幅下降（实测 -%.0f%%）" % drop, drop >= 50, round(drop, 1))

        # 规则七：字数砍掉三成（模板写 -31%）
        han = (before_m["hanzi"] - after_m["hanzi"]) / float(before_m["hanzi"]) * 100
        check("规则七的 -31%% 与实测对齐（实测 -%.0f%%）" % han, 25 <= han <= 40, round(han, 1))
    else:
        skip("模板数字对齐", "样本不在，无法复算")

    print("\n【4】不许把 n=1 写成铁律")
    sec = tpl.split("## 作者改稿实测", 1)
    check("模板有“作者改稿实测”小节", len(sec) == 2)
    if len(sec) == 2:
        block = sec[1].split("# 本章任务", 1)[0]
        check("明说了‘只有一个样本’", "只有这一个样本" in block, block[:60])
        check("明说了写成倾向不是铁律", ("倾向" in block) and ("不是铁律" in block), "")
        # 三节里不许出现“必须 + 百分比”的命令句（那正是把 n=1 当铁律的形态）
        bad = re.findall(r"必须[^。\n]{0,20}\d+%", block)
        check("三节里没有‘必须…%’这种命令句", not bad, bad[:3])

    print("\n" + "=" * 60)
    print("  通过 %d / 失败 %d / 跳过 %d" % (len(PASS), len(FAIL), len(SKIP)))
    for f in FAIL:
        print("    -", f)
    print("=" * 60)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
