# -*- coding: utf-8 -*-
"""结构指标 CLI（零 token，只读；`--write` 才落盘）。

回答一个七维账本回答不了的问题：**这份稿子的对白是不是死板**。

七维评审只验“引句能否逐字命中原文 + 维不缺”，不判断好坏 —— 实测 8.14 分、
4 批 complete=True，同一份文本的 1269 句对白里只有 33 句问号，几乎全是单回合问答。
本命令把六项**确定性结构指标**算出来（问号占对白 / 连续单回合问答 / 角色句长差 /
极短独立段密度 / 对话段占比 / 平均段长），越线就标“需人工抽样”。

**不给文学分、不合成总分** —— 机器判不了“写得好不好”，那是作者的活。

用法（workdir = 项目根，Python 用项目 .venv）:

    python scripts/judge_structure.py                 # 打印摘要（不落盘）
    python scripts/judge_structure.py --json          # 机读
    python scripts/judge_structure.py --chapter 3     # 只看第 3 章
    python scripts/judge_structure.py --locate        # 越线项拆到段级（定位到第几段）
    python scripts/judge_structure.py --write         # 落盘 data/review/structure.{json,md}
    python scripts/judge_structure.py --root <其他书>

    # 闭环：同一章改前/改后对照（回答“这次改动到底改好了没有”）
    python scripts/judge_structure.py --compare-before a.md --compare-after b.md

退出码：0 = 无越线项；1 = 有章节需人工抽样；2 = 读取/口径失败。
阈值只在 `data/judge/caliber.json`（J16–J21），代码里不写死。
"""
import argparse
import json
import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
DEFAULT_ROOT = SCRIPTS_DIR.parent
sys.path.insert(0, str(SCRIPTS_DIR))

from utils.interp_guard import ensure_working_python  # noqa: E402

ensure_working_python("scripts/judge_structure.py")

from utils.judge import structure as st  # noqa: E402

REVIEW_DIR = "data/review"


def _run_compare(before, after, as_json):
    """改前/改后对照：六项逐项给 improved / worse / same / unknown。

    为什么要它（2026-12-07）：只报“越线”是报警，不报“改完有没有变好”就不是闭环。
    而且**双向都看** —— 只看收敛的话，把段落删到只剩一句也能让平均数“变好”。
    """
    from utils.judge.locate import summary as _summary

    b = Path(before)
    a = Path(after)
    for p in (b, a):
        if not p.is_file():
            print("[ERROR] 找不到稿子：%s" % p, file=sys.stderr)
            return 2
    mb = st.measure(b.read_text(encoding="utf-8", errors="replace"))
    ma = st.measure(a.read_text(encoding="utf-8", errors="replace"))
    out = _summary(mb, ma)
    if as_json:
        print(json.dumps({"ok": True, "before": mb, "after": ma, **out},
                         ensure_ascii=False, indent=2))
    else:
        print("[structure-compare] 改稿前后 · %s → %s" % (b.name, a.name))
        print()
        for r in out["rows"]:
            def fmt(v):
                if v is None:
                    return "—"
                return ("%.1f%%" % (v * 100)) if r["unit"] == "比例" else ("%.2f" % v)
            mark = {"improved": "✓ 变好", "worse": "✗ 变差",
                    "same": "= 没变", "unknown": "? 数据不足"}[r["verdict"]]
            print("  %-12s %8s → %8s   %s" % (r["label"], fmt(r["before"]),
                                              fmt(r["after"]), mark))
        print()
        print("结论：" + out["text"])
    return 0


def main():
    ap = argparse.ArgumentParser(description="阶段 5 结构指标（零 token）")
    ap.add_argument("--root", default=str(DEFAULT_ROOT), help="项目根目录")
    ap.add_argument("--json", action="store_true", help="输出机读 JSON")
    ap.add_argument("--chapter", type=int, default=None, help="只看第 N 章")
    ap.add_argument("--locate", action="store_true",
                    help="把越线项拆到段级（每项给出第几段 + 首句摘录）")
    ap.add_argument("--write", action="store_true",
                    help="落盘到 data/review/structure.json + structure.md（stage5 会自动做）")
    ap.add_argument("--compare-before", default="", help="闭环：改前的稿（.md/.txt）")
    ap.add_argument("--compare-after", default="", help="闭环：改后的稿")
    args = ap.parse_args()

    if args.compare_before or args.compare_after:
        if not (args.compare_before and args.compare_after):
            print("[ERROR] --compare-before 与 --compare-after 要成对给",
                  file=sys.stderr)
            return 2
        return _run_compare(args.compare_before, args.compare_after, args.json)

    root = Path(args.root).resolve()
    res = st.collect(root, limit=[args.chapter] if args.chapter else None)
    if not res.get("ok"):
        print("[ERROR] " + str(res.get("error")), file=sys.stderr)
        return 2

    # 定位（2026-12-07）：把每章越线项拆到段级。只加字段，不改既有结论 ——
    # 六项数值、needs_sampling、口径版本一个字都没动。
    if args.locate:
        from utils.judge.locate import locate_chapter
        cdir = root / "data" / "chapters" / "raw"
        for c in res.get("chapters") or []:
            if not c.get("triggered"):
                c["located"] = []
                continue
            p = cdir / ("%02d.md" % c["chapter"])
            if not p.is_file():
                c["located"] = []
                continue
            text = p.read_text(encoding="utf-8", errors="replace")
            c["located"] = locate_chapter(text, c["triggered"])

    if args.write:
        out = st.write(root / REVIEW_DIR, res)
        print("[structure] 已写入 " + str(out))

    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(st.render_markdown(res))
        if args.locate:
            print(_render_located(res))

    need = (res.get("summary") or {}).get("needs_sampling") or []
    return 1 if need else 0


def _render_located(res):
    """定位结果的人读版：只说“第几段贡献了多少”，不说“这段该删”。"""
    lines = ["", "## 越线项定位到段（只给证据，改不改你定）", ""]
    any_hit = False
    for c in res.get("chapters") or []:
        rows = c.get("located") or []
        if not rows:
            continue
        any_hit = True
        lines.append("### 第 %d 章" % c["chapter"])
        for r in rows:
            lines.append("- **%s** %s（%s线 %s）：%s" % (
                r["label"],
                ("%.1f%%" % (r["value"] * 100)) if r["unit"] == "比例" else r["value"],
                "低于" if r["direction"] == "min" else "高于",
                ("%.1f%%" % (r["limit"] * 100)) if r["unit"] == "比例" else r["limit"],
                r.get("hint") or ""))
            if r.get("items_kind") == "speakers":
                for it in r.get("items") or []:
                    lines.append("    · %s：%d 句，平均 %.1f 字" %
                                 (it["speaker"], it["turns"], it["avg"]))
                if len(r.get("items") or []) < 2:
                    lines.append("    （说话人不足两人 —— 这一项判不了，不是合格）")
            else:
                for it in (r.get("items") or [])[:6]:
                    if "pairs" in it:
                        lines.append("    · 最长一串 %d 组，第 %s–%s 段：%s" % (
                            it["pairs"], it.get("from_para"), it.get("to_para"),
                            it.get("sample") or ""))
                    elif "quote" in it:
                        lines.append("    · 第 %s 段（陈述句，不是提问）：%s" %
                                     (it.get("para"), it["quote"]))
                    else:
                        lines.append("    · 第 %s 段（%s 汉字）：%s" % (
                            it.get("para"), it.get("hanzi"), it.get("text") or ""))
        lines.append("")
    if not any_hit:
        lines.append("这一轮没有需要定位的越线项。")
    return "\n".join(lines)


if __name__ == "__main__":
    sys.exit(main())
