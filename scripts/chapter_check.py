# -*- coding: utf-8 -*-
"""章后检查 CLI（2026-12-22，12-13 报告卡 4）。

用法（在项目根执行）：
    python scripts/chapter_check.py --options --chapter 2
    python scripts/chapter_check.py --chapter 2 --rules rule:xxx --show-prompt
    python scripts/chapter_check.py --chapter 2 --rules rule:xxx \
        --items sc-0001 --relationships sc-0002 --mental sc-0003
    python scripts/chapter_check.py --chapter 2 --revision rev-ch02-0001 ...

只读检查：不改正文、设定、章后记录；只有 `--show-prompt` 不调模型、其余走
`make_client(cfg, "checker")` 的单轮调用（许可 / 引擎闸交给 make_client）。
`--options` 与 `--show-prompt` 零 token。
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

from utils import chapter_check as C                          # noqa: E402


def _ids(value):
    if value in (None, ""):
        return []
    if isinstance(value, list):
        parts = value
    else:
        parts = str(value).split(",")
    out = []
    for p in parts:
        s = str(p).strip()
        if s and s not in out:
            out.append(s)
    return out


def _selection(args):
    return {
        "world_rules": _ids(args.rules),
        "item_ownership": _ids(args.items),
        "relationship_state": _ids(args.relationships),
        "mental_state": _ids(args.mental),
    }


def _print_options(data):
    print("章后检查可选资料 · 第 %s 章（只读，零 token）" % data.get("chapter"))
    if not data.get("chapter_exists"):
        print("  提醒：这一章还没有正文，固定版本会在正式检查时失败。")
    opts = data.get("options") or {}
    for key in C.CHECK_TYPES:
        items = opts.get(key) or []
        print("\n## %s（%d）" % (C.CHECK_LABELS[key], len(items)))
        if not items:
            print("  （没有可选项）")
            continue
        for it in items:
            if key == "world_rules":
                print("- %s  %s" % (it.get("id"), it.get("name") or ""))
                if it.get("statement"):
                    print("    %s" % str(it.get("statement"))[:200])
            else:
                print("- %s  %s" % (it.get("id"), json.dumps(it, ensure_ascii=False)))
    for w in data.get("warnings") or []:
        print("\n警告：" + w)


def _print_prompt(plan):
    for m in plan.get("messages") or []:
        print("=== %s ===" % m.get("role"))
        print(m.get("content") or "")
        print()


def _print_result(payload):
    rev = payload.get("revision") or {}
    print("章后检查 · 第 %s 章 · %s v%s（%s）"
          % (payload.get("chapter"), rev.get("revision_id") or "?",
             rev.get("version") or "?", rev.get("content_hash") or "?"))
    for key in C.CHECK_TYPES:
        items = (payload.get("findings") or {}).get(key) or []
        print("\n## %s（%d）" % (C.CHECK_LABELS[key], len(items)))
        for f in items:
            print("- %s" % f.get("message"))
            print("  涉及资料：%s" % "、".join(str(x) for x in (f.get("source_ids") or [])))
            print("  原文：“%s”（start=%s）" % (f.get("quote") or "", f.get("start")))
    sug = payload.get("mental_state_suggestion")
    if sug:
        print("\n## 心理状态建议（最多一条）")
        print("- 人物：%s → %s" % (sug.get("character_id"), sug.get("state")))
        print("  原文：“%s”（start=%s）" % (sug.get("quote") or "", sug.get("start")))
    st = payload.get("stats") or {}
    print("\n统计：有效疑点 %s；建议 %s；丢弃 %s（%s）"
          % (st.get("findings"), "1" if st.get("suggestion") else "0",
             st.get("discarded"), json.dumps(st.get("discarded_by_reason") or {},
                                             ensure_ascii=False)))
    print("模型：%s；token 入/出：%s/%s；金额：%s"
          % (payload.get("model"), (payload.get("usage") or {}).get("prompt_tokens"),
             (payload.get("usage") or {}).get("completion_tokens"),
             payload.get("cost_yuan")))
    print("注：检查结果只供作者阅读，不改任何记录；是否入账由作者决定。")


def main(argv=None):
    ap = argparse.ArgumentParser(description="章后检查（固定版本、只检查作者勾选资料）")
    ap.add_argument("--root", default=".", help="项目根（默认当前目录）")
    ap.add_argument("--chapter", required=True, help="要检查的章号")
    ap.add_argument("--revision", default=None, help="固定版本 revision_id（可选）")
    ap.add_argument("--rules", default=None, help="勾选的世界规则编号，逗号分隔")
    ap.add_argument("--items", default=None, help="勾选的物品归属记录编号，逗号分隔")
    ap.add_argument("--relationships", default=None, help="勾选的人物关系状态记录编号，逗号分隔")
    ap.add_argument("--mental", default=None, help="勾选的人物心理状态记录编号，逗号分隔")
    ap.add_argument("--options", action="store_true", help="列出可选资料，不调模型")
    ap.add_argument("--show-prompt", action="store_true", help="打印提示词，不调模型")
    ap.add_argument("--json", action="store_true", help="JSON 输出")
    ap.add_argument("--max-tokens", type=int, default=C.MAX_TOKENS,
                    help="单次请求输出上限（dsh 下只作观测）")
    args = ap.parse_args(argv)
    try:
        if args.options:
            data = C.list_options(args.root, args.chapter)
            if args.json:
                print(json.dumps(data, ensure_ascii=False, indent=2))
            else:
                _print_options(data)
            return 0
        if args.show_prompt:
            plan = C.build_request(args.root, chapter=args.chapter,
                                   revision_id=args.revision,
                                   selection=_selection(args))
            if args.json:
                print(json.dumps({"revision": plan.get("revision"),
                                  "selection": plan.get("selection"),
                                  "messages": plan.get("messages")},
                                 ensure_ascii=False, indent=2))
            else:
                _print_prompt(plan)
            return 0
        ok, msg, payload = C.run_check(
            args.root, chapter=args.chapter, revision_id=args.revision,
            selection=_selection(args), max_tokens=args.max_tokens)
        if not ok:
            print("检查未完成：" + (msg or "未知原因"), file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            _print_result(payload)
        return 0
    except C.CheckError as e:
        print("检查未开始：" + str(e), file=sys.stderr)
        return 2
    except Exception as e:                                     # noqa: BLE001
        print("检查失败：%s: %s" % (type(e).__name__, e), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
