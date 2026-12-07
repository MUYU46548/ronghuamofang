# -*- coding: utf-8 -*-
"""AI 腔密度进验收线（2026-12-07，P1 第 3 条）。

## 要治的病

`utils/ai_voice.scan_density()` 早就能算“冒号密度 / 数字密度”，
`nfctl cliche` 也能逐章跑 —— 但它**没有进任何门**：
算出来的数只在一份报告里躺着，第 4 章比第 3 章更糟也没人拦。

这正是文本质量那条卡里的第 3 条短板：**能报警，但不进验收线**。

## 判据（每一条都能红）

1. **连续 3 章不降 → 标“需人工抽样”**：第 N-2、N-1、N 三章里，
   每一章的 AI 腔命中数都 ≥ 前章、且合计 > 0 → 这一段趋势在恶化，必须提示。
2. **只有 1 章不判趋势**（样本不足说 N/A，不猜）。
3. **样本不足（汉字 < 下限）不判**（`scan_density` 的 `applicable=False`）。
4. **降了就不报**：命中数持续下降 = 在改善，不该在验收线上喊。
5. **只报告，不阻断**：结论里不会出现“不合格 / 必须重写”这类词 ——
   与项目既有纪律一致（AI 腔是证据，不是结论）。

## 为什么是“连续 3 章不降”而不是“全书均值超线”

均值会把“第 1 章很干净、第 8–12 章一路变脏”平均掉 —— 而后者才是真问题。
连续编号的篇章是**同一支笔写的**，趋势比均值更能说明“越写越像 AI”。

用法：python tests/unit/test_ai_voice_gate.py
"""
import io
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  → " + str(detail)[:220]) if detail else ""))


def _chap(colons, digits, body):
    """造一段“正文”：大部分是汉字，按需插入冒号与数字。"""
    return body + ("。" + "他数了" + str(digits) + "下：" + "、" * 0 + "数完了") * colons


def main():
    from utils.ai_voice import scan_density, trend

    print("=" * 66)
    print("  AI 腔密度进验收线（连续 3 章不降 → 需人工抽样）")
    print("=" * 66)

    print("\n【1】趋势函数存在且形状对")
    check("有 trend()（否则这条闸无处可挂）", callable(trend))

    # 造三章：命中**类别数**逐章递增（0 → 1 → 2）。
    # ⚠️ 别用“冒号越来越多”：冒号只贡献 1 个 flag，涨到第 3 章还是 1 条，
    # 趋势看着像“持平”而不是“恶化”（第一版就这么假红过）。
    base = ("雾从港口爬上来，停在窗棂上。他伸手碰了一下叶子，叶子碎了。" * 20)
    ch1 = scan_density(base)                                    # 0 条
    ch2 = scan_density(base + "。他数了三下：一、二、三" * 3)      # 1 条（冒号）
    # 第 3 章：冒号 + 数字双双越线 → 2 条
    ch3 = scan_density(base + "。他数了三下：一、二、三 47 88 123 456 789 "
                             "12 34 56 78 90 11 22 33 44 55" * 3)
    print("    三章冒号/千字：%.2f → %.2f → %.2f"
          % (ch1["colon_per_kchar"], ch2["colon_per_kchar"], ch3["colon_per_kchar"]))
    check("样本够长，三章都适用",
          all(c.get("applicable") for c in (ch1, ch2, ch3)),
          [c.get("chars") for c in (ch1, ch2, ch3)])

    print("\n【2】连续 3 章不降 → 标需人工抽样")
    rising = trend([ch1, ch2, ch3], [1, 2, 3])
    check("三章递增时被判为“恶化”", rising.get("worsening") is True,
          {k: v for k, v in rising.items() if k != "rows"})
    check("点名是哪三章", rising.get("chapters") == [1, 2, 3], rising.get("chapters"))
    check("给出人话结论", bool(rising.get("text")), rising.get("text"))
    check("结论里不出现“不合格/必须重写”这类判决词",
          not any(w in (rising.get("text") or "") for w in ("不合格", "必须重写", "判失败")),
          rising.get("text"))

    print("\n【3】降了就不报（在改善）")
    falling = trend([ch3, ch2, ch1], [1, 2, 3])
    check("三章递减时不判恶化", falling.get("worsening") is False,
          {k: v for k, v in falling.items() if k != "rows"})
    check("结论说明在改善或没恶化",
          ("改善" in (falling.get("text") or "")) or ("没" in (falling.get("text") or "")),
          falling.get("text"))

    print("\n【4】只有 1–2 章 → 不判趋势（N/A，不猜）")
    one = trend([ch2], [2])
    check("只有 1 章时 worsening=None（判不了，不是合格）",
          one.get("worsening") is None, one.get("worsening"))
    check("明说样本不足", "不够" in (one.get("text") or "") or "不足" in (one.get("text") or ""),
          one.get("text"))
    two = trend([ch1, ch3], [1, 2])
    check("只有 2 章时同样不判", two.get("worsening") is None, two.get("worsening"))

    print("\n【5】样本不足（短章）不参与趋势")
    short = scan_density("雾从港口爬上来。")
    check("短章 applicable=False", short.get("applicable") is False, short)
    with_short = trend([ch1, short, ch3], [1, 2, 3])
    check("夹一个不可用的章 → 不硬凑三章连涨",
          with_short.get("worsening") is None or with_short.get("worsening") is False,
          {k: v for k, v in with_short.items() if k != "rows"})

    print("\n【6】平着不动算不算恶化")
    flat = trend([ch2, ch2, ch2], [1, 2, 3])
    check("三章完全一样 → 不算恶化（“不降”要说清是哪一种）",
          flat.get("worsening") is False, {k: v for k, v in flat.items() if k != "rows"})

    print("\n" + "=" * 60)
    print("  通过 %d / 失败 %d" % (len(PASS), len(FAIL)))
    for f in FAIL:
        print("    -", f)
    print("=" * 60)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
