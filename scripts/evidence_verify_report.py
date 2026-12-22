# -*- coding: utf-8 -*-
"""讨论引文核验报告（只读 CLI，2026-12-22）。

用法（在项目根执行）：
    python scripts/evidence_verify_report.py                 # 全部章/全部主题
    python scripts/evidence_verify_report.py --chapter 3
    python scripts/evidence_verify_report.py --topic 结局要不要开信
    python scripts/evidence_verify_report.py --json

只读：不改讨论稿、不改 .ai.json、不改正文；讨论轮的“全失配整轮丢弃”规则不变。
"""
import argparse
import json
import sys
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from utils import evidence_verify_report as R                      # noqa: E402


def _chapter_arg(value):
    if value in (None, ""):
        return None
    s = str(value).strip().lower()
    return "book" if s == "book" else int(s)


def main(argv=None):
    ap = argparse.ArgumentParser(description="讨论引文核验报告（只读，零 token）")
    ap.add_argument("--root", default=".", help="项目根（默认当前目录）")
    ap.add_argument("--chapter", default=None, help="章号；缺省全部；book 表示书级讨论")
    ap.add_argument("--topic", default=None, help="讨论主题（按文件名 slug；缺省全部）")
    ap.add_argument("--json", action="store_true", help="输出 JSON（默认 Markdown）")
    args = ap.parse_args(argv)
    try:
        chapter = _chapter_arg(args.chapter)
    except ValueError:
        print("chapter 必须是整数或 book", file=sys.stderr)
        return 2
    rep = R.build(args.root, chapter=chapter, topic=args.topic)
    if args.json:
        print(json.dumps(rep, ensure_ascii=False, indent=2))
    else:
        print(R.render_markdown(rep), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
