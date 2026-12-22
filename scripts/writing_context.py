# -*- coding: utf-8 -*-
"""写作上下文白名单清单（2026-12-22，12-13 报告卡 5）。

用法（在项目根执行；全部只读、零模型）：
    python scripts/writing_context.py --chapter 2
    python scripts/writing_context.py --chapter 2 --volume v1 --part p1 --scene s1
    python scripts/writing_context.py --chapter 2 --participants character:c001,item:i001
    python scripts/writing_context.py --chapter 2 --manifest-only --json
    python scripts/writing_context.py --chapter 2 --json

默认打印 `block`（白名单文本）和“实际送入模型的内容清单”；`--manifest-only` 只打清单；
`--json` 打完整结果（含 context / block / manifest / notes）。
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

from utils import writing_context as W                        # noqa: E402


def _arg_list(value):
    if value in (None, ""):
        return None
    out = []
    for x in str(value).split(","):
        s = x.strip()
        if s and s not in out:
            out.append(s)
    return out


def _print_manifest(manifest):
    print("## 实际送入模型的内容清单")
    print("章：%s；范围：%s" % (manifest.get("chapter"), manifest.get("scope")))
    print("参与实体：%s" % ("、".join(manifest.get("participants") or []) or "（无）"))
    print("白名单违规：%d" % len(manifest.get("violations") or []))
    for row in manifest.get("fields") or []:
        print("- [%s] %s（item=%s，%s 字）"
              % (row.get("section"), row.get("field"), row.get("item_id"),
                 row.get("chars")))
    print("说明：" + str(manifest.get("note") or ""))


def main(argv=None):
    ap = argparse.ArgumentParser(description="写作上下文白名单（只读，零模型）")
    ap.add_argument("--root", default=".", help="项目根（默认当前目录）")
    ap.add_argument("--chapter", required=True, help="章号（本段对应的章）")
    ap.add_argument("--volume", default=None, help="当前卷编号")
    ap.add_argument("--part", default=None, help="当前篇编号")
    ap.add_argument("--scene", default=None, help="当前场景编号")
    ap.add_argument("--participants", default=None, help="参与实体编号，逗号分隔")
    ap.add_argument("--no-preceding", action="store_true", help="不带上章正文")
    ap.add_argument("--manifest-only", action="store_true", help="只输出内容清单")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    args = ap.parse_args(argv)
    try:
        result = W.build_context(
            args.root, chapter=args.chapter,
            volume=args.volume, part=args.part, scene=args.scene,
            participants=_arg_list(args.participants),
            include_preceding=not args.no_preceding)
    except W.ContextError as e:
        print("上下文未生成：" + str(e), file=sys.stderr)
        return 2
    except Exception as e:                                     # noqa: BLE001
        print("上下文生成失败：%s: %s" % (type(e).__name__, e), file=sys.stderr)
        return 1

    if args.json:
        if args.manifest_only:
            print(json.dumps(result.get("manifest") or {}, ensure_ascii=False, indent=2))
        else:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    if args.manifest_only:
        _print_manifest(result.get("manifest") or {})
        return 0
    block = result.get("block") or ""
    if block:
        print(block)
        print()
    _print_manifest(result.get("manifest") or {})
    notes = result.get("notes") or []
    if notes:
        print("\n说明：")
        for n in notes:
            print("- " + str(n))
    return 0


if __name__ == "__main__":
    sys.exit(main())
