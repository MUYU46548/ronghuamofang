# -*- coding: utf-8 -*-
"""导出前闸门：破折号/省略号滥用密度 + 叙述碎段（2026-12-29，用户反馈 3/4）。

阈值定标来自 OB35 两稿实测（见 utils/prose_metrics.py 注释）：
- 破折号/省略号：>20 组/万字只提示，>40 组/万字硬拦；
- 叙述碎段（对白段排除）：叙述段 ≥20 且 ≤20 汉字占比、单句成段占比**同时** >50% 才拦。

本用例锁：
1. 干净文本不误伤；
2. 破折号 45/万字 → error（标点密度）；
3. 省略号 25/万字 → warning（不拦）；
4. 叙述碎段 → error + 样本；
5. 对白密集/长段叙述不误伤；
6. quality_checklist 与 export_check 两个入口用的是同一判据。

用法：python tests/unit/test_style_gates.py
"""
import io
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from utils import prose_metrics as pm                              # noqa: E402
from utils.export_check import check_merged_md                    # noqa: E402
import quality_checklist as qc                                   # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  -> " + str(detail)[:200]) if detail else ""))


def _clean():
    para = ("他推门进来，屋里很静，桌上的茶已经凉了。墙上挂着一张旧地图，"
            "边角卷起，像被人反复翻看过。窗外的雨声细细密密，落在屋檐上。")
    return "\n\n".join([para] * 25)


def _long_hanzi(n=1200):
    """无标点的长段：只用于把标点密度分母撑到 1200 汉字（避免碎段误触）。"""
    unit = "他推门进屋看见桌上茶凉墙上地图卷边窗外雨声落在屋檐"
    return (unit * (n // len(unit) + 1))[:n]


def _dash_text(pairs):
    return _long_hanzi(1200) + ("——" * pairs)


def case_clean():
    v = pm.style_violations(_clean())
    check("干净长段文本零 errors/零 warnings",
          not v["errors"] and not v["warnings"], (v["errors"], v["warnings"]))
    check("干净文本仍能读出指标",
          v["metrics"]["narrative_paragraphs"] == 25
          and v["metrics"]["narrative_short_ratio"] == 0.0, v["metrics"])


def case_dash_density():
    v = pm.style_violations(_dash_text(5))       # 5 / 1200 → 41.7/万字
    check("破折号 45/万字 → error",
          any("标点密度：破折号" in e for e in v["errors"]), v["errors"])
    check("破折号超硬上限时不是 warning",
          not any("破折号" in w for w in v["warnings"]), v["warnings"])
    v2 = pm.style_violations(_dash_text(3))      # 3 / 1200 → 25/万字
    check("破折号 25/万字 → 只 warning",
          any("破折号" in w for w in v2["warnings"])
          and not any("破折号" in e for e in v2["errors"]),
          (v2["errors"], v2["warnings"]))


def case_ellipsis_density():
    text = _long_hanzi(1200) + ("……" * 3)       # 3 / 1200 → 25/万字
    v = pm.style_violations(text)
    check("省略号 25/万字 → warning（不拦）",
          any("省略号" in w for w in v["warnings"])
          and not any("省略号" in e for e in v["errors"]),
          (v["errors"], v["warnings"]))
    v2 = pm.style_violations(_long_hanzi(1200) + ("……" * 5))
    check("省略号 40+/万字 → error",
          any("标点密度：省略号" in e for e in v2["errors"]), v2["errors"])


def case_narrative_fragment():
    text = "\n\n".join(["他沉默了五秒。"] * 25)
    v = pm.style_violations(text)
    check("叙述碎段 → 碎段 error",
          any(e.startswith("碎段：") for e in v["errors"]), v["errors"])
    check("碎段错误带实段样本", len(v["samples"]) >= 1 and "他沉默了五秒" in v["samples"][0],
          v["samples"])
    check("对白段不计入碎段（引号开头的短句不触发）",
          not any(e.startswith("碎段：") for e in
                  pm.style_violations("\n\n".join(["“走吧。”"] * 25))["errors"]))
    # 对白很碎 + 叙述很完整 → 不应因对白被判碎段
    long_para = ("他推开门，屋里的灯还亮着，桌上的茶早就凉了，窗外的雨也停了，"
                 "只有墙上的旧钟还在不紧不慢地走着。")
    text2 = "\n\n".join(["“走吧。”"] * 30 + [long_para] * 20)
    v2 = pm.style_violations(text2)
    check("对白密集但叙述段健康 → 不判碎段",
          not any(e.startswith("碎段：") for e in v2["errors"]), v2["errors"])


def case_two_entrypoints():
    frag = "\n\n".join(["他沉默了五秒。"] * 25)
    qc_issues = qc.check_style_violations(frag, 1)
    check("quality_checklist 入口拦碎段",
          any("碎段" in x for x in qc_issues), qc_issues)
    md = "## 第1章 起风\n\n" + frag
    errs, _ = check_merged_md(md)
    check("export_check 入口拦碎段",
          any("碎段" in e for e in errs), errs)
    qc_dash = qc.check_style_violations(_dash_text(5), 1)
    check("quality_checklist 入口拦破折号密度",
          any("标点密度" in x and "破折号" in x for x in qc_dash), qc_dash)
    errs2, _ = check_merged_md("## 第1章 起风\n\n" + _dash_text(5))
    check("export_check 入口拦破折号密度",
          any("标点密度" in e and "破折号" in e for e in errs2), errs2)


def main():
    print("=" * 66)
    print("导出前闸门：标点密度 + 叙述碎段")
    print("=" * 66)
    for fn in (case_clean, case_dash_density, case_ellipsis_density,
               case_narrative_fragment, case_two_entrypoints):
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
