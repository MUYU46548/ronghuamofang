# -*- coding: utf-8 -*-
"""世界规则卡 CLI（2026-12-22，12-13 报告卡 7）。

用法（在项目根执行）：
    python scripts/world_rule_cards.py --list [--status pending_confirmation] [--json]
    python scripts/world_rule_cards.py --draft            # 预演：只读现有规则，打印将生成的草稿
    python scripts/world_rule_cards.py --draft --yes      # 真正写入 data/state/world_rule_cards.json
    python scripts/world_rule_cards.py --confirm wr-0001  # 作者确认（进入写作上下文）
    python scripts/world_rule_cards.py --discard wr-0002  # 放弃草稿

`--list` 与 `--draft`（不带 `--yes`）只读、不调模型；`--draft --yes` / `--confirm` /
`--discard` 都是作者动作（数据层要求 confirmed=True；这里由命令行作者显式执行）。
"""
import argparse
import json
import sys
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

try:
    from utils.console import ensure_utf8_stdout
    ensure_utf8_stdout()
except Exception:                                              # noqa: BLE001
    pass

from utils import world_rule_cards as WRC                     # noqa: E402


def _print_cards(cards):
    if not cards:
        print("（没有世界规则卡）")
        return
    for c in cards:
        print("[%s] %s  %s"
              % (WRC.STATUS_LABELS.get(c.get("status"), c.get("status")),
                 c.get("id"), c.get("name")))
        print("  类别：%s · 优先级：%s · 范围：%s%s"
              % (c.get("category") or "未分类", c.get("rule_order"),
                 c.get("scope_type"),
                 (":" + "、".join(c.get("scope_entity_ids") or []))
                 if c.get("scope_type") == "entities" else ""))
        print("  正文：%s" % (c.get("statement") or ""))
        if c.get("enforcement"):
            print("  强制：%s" % c["enforcement"])
        for i, ex in enumerate(c.get("exceptions") or [], 1):
            print("  例外%d：条件：%s；效果：%s"
                  % (i, ex.get("condition") or "", ex.get("effect") or ""))
        if c.get("notes"):
            print("  草稿提示：" + "；".join(str(x) for x in c["notes"]))
        if c.get("source"):
            print("  来源：%s" % c["source"])


def main(argv=None):
    ap = argparse.ArgumentParser(description="世界规则卡（转换草稿 / 作者确认；零模型）")
    ap.add_argument("--root", default=".", help="项目根（默认当前目录）")
    ap.add_argument("--list", action="store_true", help="列出规则卡")
    ap.add_argument("--status", default=None,
                    help="配合 --list：pending_confirmation / confirmed / discarded")
    ap.add_argument("--draft", action="store_true", help="从现有规则生成草稿（不带 --yes 只预演）")
    ap.add_argument("--yes", action="store_true", help="配 --draft：真正写入草稿")
    ap.add_argument("--confirm", default=None, help="确认一条草稿（作者动作）")
    ap.add_argument("--discard", default=None, help="放弃一条草稿（作者动作）")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    args = ap.parse_args(argv)
    try:
        if args.list:
            data = WRC.list_cards(args.root, status=args.status)
            if args.json:
                print(json.dumps(data, ensure_ascii=False, indent=2))
            else:
                print("世界规则卡：%s" % (
                    "、".join("%s %d" % (WRC.STATUS_LABELS[s], data["summary"].get(s, 0))
                             for s in WRC.STATUSES)))
                _print_cards(data["cards"])
            return 0
        if args.draft:
            if not args.yes:
                items, warnings = WRC._read_sources(args.root)     # noqa: SLF001
                preview = []
                for i, (src, item) in enumerate(items, 1):
                    card, notes = WRC._draft_one("wr-preview", src, item, i)  # noqa: SLF001
                    if card is None:
                        warnings.extend("%s：%s" % (src, n) for n in notes)
                    else:
                        preview.append(card)
                if args.json:
                    print(json.dumps({"preview": preview, "warnings": warnings,
                                      "note": "预演未写盘；加 --yes 才写入"},
                                     ensure_ascii=False, indent=2))
                else:
                    print("预演（未写盘）：将生成 %d 条草稿" % len(preview))
                    _print_cards(preview)
                    for w in warnings:
                        print("警告：" + w)
                return 0
            ok, res = WRC.draft_from_sources(args.root, confirmed=True)
            if not ok:
                print("草稿未生成：%s" % res, file=sys.stderr)
                return 1
            if args.json:
                print(json.dumps(res, ensure_ascii=False, indent=2))
            else:
                print("已生成 %d 条草稿（待作者确认）" % res["created"])
                _print_cards(res["cards"])
                for s in res.get("skipped") or []:
                    print("跳过（已存在）：%s %s" % (s.get("name"), s.get("source")))
                for w in res.get("warnings") or []:
                    print("警告：" + w)
            return 0
        if args.confirm:
            ok, res = WRC.confirm_card(args.root, args.confirm, confirmed=True)
            if not ok:
                print("确认失败：%s" % res, file=sys.stderr)
                return 1
            print("已确认 %s（现在会进入写作上下文）" % args.confirm)
            return 0
        if args.discard:
            ok, res = WRC.discard_card(args.root, args.discard, confirmed=True)
            if not ok:
                print("放弃失败：%s" % res, file=sys.stderr)
                return 1
            print("已放弃 %s（不会进入写作上下文）" % args.discard)
            return 0
        ap.print_help()
        return 2
    except WRC.RuleCardError as e:
        print("规则卡操作失败：%s" % e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
