# -*- coding: utf-8 -*-
"""提示词前缀纪律（2026-12-07 立，把 `docs/agents/prompt-prefix.md` 的口头规矩变成闸）。

## 为什么要这条

`prompts/stage4_writing.md` 的 body 里，**第一处 `\n---\n` 之前**那一段是每章都要
逐字重发的部分。模型的前缀缓存按“请求开头逐字相同”命中，而写作阶段输入量远大于
输出量 —— 所以这一段只要动一个字，每章的输入 token 就全部重算。

2026-09-23 实测：章节号写在正文第 1 行，分叉点落在第 15 个字符，
前缀命中率上限只有 **1.2%**；重排后到 **77.6%**。

纪律一直写在文档里，但**没有判据** —— 谁改模板时顺手往前面加一句话，没人会红。
本用例把它变成会失败的东西：把“当前静态段”的 sha256 钉在 `ci/prompt-prefix.json`，
改了就必须显式更新那份基线（那一步会被人看见）。

## 判据

1. **静态段哈希必须与基线一致**（改了就红，提示“要么挪到分隔线后，要么更新基线”）；
2. **静态段里不许出现逐章变化的占位符**（`{{n}}` / `{{prev_tail}}` / `{{style_samples}}`
   这类一出现，前缀就废了）；
3. 基线文件必须存在 —— 没有基线时**不静默通过**，而是报“没基线 = 这条闸没生效”。

用法：
    python tests/unit/test_prompt_prefix_guard.py
    python tests/unit/test_prompt_prefix_guard.py --update-baseline   # 有意改前面时
"""
import hashlib
import io
import json
import re
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = ROOT / "prompts" / "stage4_writing.md"
FACTORY = ROOT / "prompts" / "factory" / "stage4_writing.md"
BASELINE = ROOT / "ci" / "prompt-prefix.json"

PASS, FAIL = [], []

#: 逐章变化的占位符：出现在静态段里就等于把缓存分叉点提前了
VOLATILE = re.compile(r"\{\{\s*(n|prev_tail|style_samples|chapter_samples|"
                      r"decompose_samples|character_cards|world_context|"
                      r"kb_context|rolling|discussion_block|memory_block)\s*\}\}")


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  → " + str(detail)[:240]) if detail else ""))


def _markers(b):
    """body 里所有“独占一行的 ---”的位置。"""
    return [m for m in re.finditer(rb"(?m)^---\s*$", b)]


def split_parts(path):
    """返回 (frontmatter_bytes, static_head_bytes, rest_bytes)。

    - frontmatter：第一对 `---` 之间（不进任务文本，`load_template` 只取 body）；
    - static_head：body 里**第一处 `\\n---\\n` 之前**的静态段（前缀就是它）；
    - rest：其后的一切（逐章变化的内容都该在这里）。
    """
    b = path.read_bytes()
    ms = _markers(b)
    if len(ms) < 2:
        return b, b"", b""
    body_start = ms[1].end()
    rest = b[body_start:]
    cut = rest.find(b"\n---\n")
    if cut < 0:
        return b[:body_start], rest, b""
    return b[:body_start], rest[:cut], rest[cut:]


def main():
    update = "--update-baseline" in sys.argv

    print("=" * 66)
    print("  提示词前缀纪律（stage4 静态段不得漂移）")
    print("=" * 66)

    check("模板存在", TEMPLATE.is_file(), str(TEMPLATE))
    if not TEMPLATE.is_file():
        return _done()

    fm, head, rest = split_parts(TEMPLATE)
    cur = hashlib.sha256(head).hexdigest()

    print("\n【1】静态段（前缀）")
    print("  静态段 %d 字节 · sha256 %s" % (len(head), cur[:20]))
    check("静态段非空（分隔线结构还在）", len(head) > 2000, len(head))

    print("\n【2】静态段里不许有逐章变化的占位符")
    hits = sorted({m.group(0) for m in VOLATILE.finditer(head.decode("utf-8", "replace"))})
    check("静态段零逐章占位符", not hits, hits)

    print("\n【3】与基线一致")
    base = {}
    if BASELINE.is_file():
        try:
            base = json.loads(BASELINE.read_text(encoding="utf-8"))
        except Exception as e:                               # noqa: BLE001
            base = {}
            check("基线文件可解析", False, str(e))
    else:
        check("基线文件存在（没有它就等于这条闸没生效）", False, str(BASELINE))

    if update:
        BASELINE.parent.mkdir(parents=True, exist_ok=True)
        BASELINE.write_text(json.dumps({
            "file": "prompts/stage4_writing.md",
            "static_head_bytes": len(head),
            "static_head_sha256": cur,
            "note": "body 里第一处 \\n---\\n 之前的静态段。改了就更新这里，"
                    "并在 docs/agents/prompt-prefix.md 记一笔为什么。",
        }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print("  [UPDATED] 基线已写入", BASELINE)
        return _done()

    want = str(base.get("static_head_sha256") or "")
    check("静态段没被改动", bool(want) and want == cur,
          ("基线 %s ≠ 当前 %s —— 要么把新增内容挪到分隔线之后，"
           "要么确认无碍后跑 --update-baseline 并记录原因" % (want[:20], cur[:20]))
          if want else "基线里没有哈希")

    print("\n【4】出厂副本必须与当前模板一致（否则“还原出厂默认”给回旧版）")
    check("prompts/factory/stage4_writing.md 存在", FACTORY.is_file(), str(FACTORY))
    if FACTORY.is_file():
        same = FACTORY.read_bytes() == TEMPLATE.read_bytes()
        check("出厂副本与当前模板逐字节一致", same,
              "跑 python scripts/prompt_factory.py --sync --yes")

    return _done()


def _done():
    print("\n" + "=" * 60)
    print("  通过 %d / 失败 %d" % (len(PASS), len(FAIL)))
    for f in FAIL:
        print("    -", f)
    print("=" * 60)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
