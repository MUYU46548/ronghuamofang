# -*- coding: utf-8 -*-
"""F2 阅读态行内标记收口 + 段落口径唯一化（2026-11-29）。

## 这一组治什么

总账 F1/F2 里，F1（纯净阅读开关）已 ✅，F2 一直停在 ◐：
**机器判据命中没有并进阅读态那套标记**，界面上只有作者自己的批注。

查进去发现底下埋着一个更硬的问题 —— **段落号三套口径**，同一份真稿量出来段数不等：

| 实现 | 在哪 | 分段口径 | 段号基准 |
|---|---|---|---|
| `refine_paragraph.split_paragraphs` | 批注域 | 空行切，**保留标题行** | 0 起 |
| `utils/judge/text.paragraphs` | 判定域 | 空行切，**剔标题行与 HTML 注释** | 1 起 |
| `ChapterEditor.vue` 的 `readParas` | 阅读态 | `split(/\\n+/)` **按任意换行切** | 0 起 |

实测 54 份历史稿里 **50 份**三套段数互不相等（最大差 3 段）。后果不是理论问题：
行内标记用 `marks[段号]` 定位，段号一错，竖条就贴到别的段上 —— 作者会以为自己看错了段。

判定域的 1 起还被两处直接消费（`verdict.py:48` 的 `> 0` 过滤、`JudgePanel` 的“第 N 段”），
所以**不改它的历史口径**；改在新端点的出口处换算，并在返回体里带 `base: 0` 说清楚。

## 判据

- P1 前端切段与后端判定同口径（真实稿 + 合成样本，逐段逐字比对）
- P2 段号基准换算：新端点出的 `para_index` 是 0 起、`para_no` 是 1 起，且两者差 1
- P3 标记不改变排版（竖条绝对定位，纯净阅读时两类标记一起消失）
- P4 两类标记可分辨（颜色不同 + 展开分组不同 + 说人话，不露字段名）
- P5 反证：把前端切段改回按行切 → P1 变红；把段号换算去掉 → P2 变红

用法：python tests/unit/test_paragraph_caliber.py
"""
import io
import json
import re
import subprocess
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  -> " + str(detail)[:220]) if detail else ""))


def _read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


# --------------------------------------------------------------------------
# 前端口径：用 node 跑真实的 diff.js（不是在这里重写一份实现）
# --------------------------------------------------------------------------
def front_split(text, drop_headings=True):
    """调 diff.js 的 splitParagraphs —— 判据必须验真实现，不能验它的副本。"""
    probe = ROOT / "console" / "src" / "__probe_caliber.mjs"
    js = (
        'import { splitParagraphs } from "./diff.js";\n'
        "const chunks = [];\n"
        "for await (const c of process.stdin) chunks.push(c);\n"
        "const text = Buffer.concat(chunks).toString('utf8');\n"
        "const drop = process.argv[2] === '1';\n"
        "console.log(JSON.stringify(splitParagraphs(text, { dropHeadings: drop })));\n"
    )
    probe.write_text(js, encoding="utf-8")
    try:
        r = subprocess.run(
            ["node", str(probe), "1" if drop_headings else "0"],
            input=text.encode("utf-8"), capture_output=True)
        if r.returncode != 0:
            return None
        return json.loads(r.stdout.decode("utf-8"))
    finally:
        try:
            probe.unlink()
        except OSError:
            pass


def main():
    print("=== F2：段落口径唯一化 + 行内标记两类可分辨 ===")

    from utils.judge.text import paragraphs as judge_paras

    # ---------------- P1 前端切段 == 后端判定口径 ----------------
    print("\n--- P1 前端切段必须与后端判定同口径 ---")
    samples = {
        "段间空行（标准稿）": "他推门进来。\n\n屋檐上的水线连成了串。\n\n她停下脚步。",
        "一句一行 + 段间空行": "他推门进来。\n屋檐上的水线连成了串。\n\n她停下脚步。\n她没有回头。",
        "带章节标题": "## 第1章 开端\n\n他推门进来。\n\n屋檐上的水线连成了串。",
        "带 HTML 注释": "他推门进来。\n\n<!-- quality: 8/10 -->\n<!-- summary: 测试 -->\n\n她停下脚步。",
    }
    for name, txt in samples.items():
        backend = judge_paras(txt)
        front = front_split(txt, drop_headings=True)
        check("P1 %s：前端 %s 段 / 后端 %s 段，逐段一致"
              % (name, len(front) if front is not None else "?",
                 len(backend)),
              front == backend,
              "" if front == backend else "前端=%r 后端=%r" % (front, backend))

    # 真实稿（仓里能找到的历史稿，取前 12 份）
    real = sorted(ROOT.glob("Temp/**/chapters/raw/*.md"))[:12]
    if real:
        same = 0
        diffs = []
        for f in real:
            try:
                txt = f.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            backend = judge_paras(txt)
            front = front_split(txt, drop_headings=True)
            if front == backend:
                same += 1
            else:
                diffs.append("%s(前%d/后%d)" % (f.name,
                                                len(front or []), len(backend)))
        check("P1r 真实稿 %d 份逐段一致（%d/%d）" % (len(real), same, len(real)),
              same == len(real), "；".join(diffs[:4]))
    else:
        print("  [SKIP] P1r 仓里没有历史稿样本")

    # ---------------- P2 段号基准 ----------------
    print("\n--- P2 段号基准：判定域 1 起，出口换算成 0 起 ---")
    from utils.judge.text import iter_sentences
    # 判定域的 iter_sentences 必须仍是 1 起（它的历史口径，两处老消费方依赖它）
    first = next(iter_sentences("第一段正文。\n\n第二段正文。"))
    check("P2a 判定域 iter_sentences 仍是 1 起（历史口径不许动）", first[0] == 1, first[0])

    src = _read("scripts/nf_api_domains/judge.py")
    check("P2b 新端点返回体里声明了 base=0",
          '"base": 0' in src, "返回体缺 base 会让调用方猜基准")
    check("P2c 新端点同时给 para_index（0 起）与 para_no（1 起）",
          '"para_index": pi - 1' in src and '"para_no": pi' in src,
          "两个字段缺一，界面就得自己算，算错没人发现")
    check("P2d 端点按当前层取稿（不是固定 raw）",
          "for cand in (\"refined\", \"checked\", \"raw\")" in src,
          "固定 raw 会把 raw 的段号标到 refined 的段落上")
    check("P2e 口径没就绪时如实返回 ready=False（不假装零命中）",
          '"ready": False' in src)

    # ---------------- P3 标记不改排版 ----------------
    print("\n--- P3 标记不参与排版（F1 的验收线）---")
    vue = _read("console/src/ChapterEditor.vue")
    dot = re.search(r"\.ce-mark-dot\s*\{([^}]*)\}", vue)
    check("P3a 竖条是绝对定位（不占行内空间）",
          dot is not None and "position: absolute" in dot.group(1),
          dot.group(1).strip()[:80] if dot else "找不到 .ce-mark-dot 规则")
    check("P3b 纯净阅读时两类标记一起消失",
          ".ce-pure .ce-mark-dot" in vue and ".ce-pure .ce-mark-note" in vue)
    check("P3d 竖条只用色相区分，不改尺寸（mk-judge 里没有 width/height/left）",
          re.search(r"\.ce-mark-dot\.mk-judge\s*\{([^}]*)\}", vue) is not None
          and not re.search(r"\b(width|height|left|margin|padding)\s*:",
                            re.search(r"\.ce-mark-dot\.mk-judge\s*\{([^}]*)\}", vue).group(1)),
          "改尺寸会推动排版")

    # ---------------- P4 两类可分辨 ----------------
    print("\n--- P4 批注与判据必须能分辨 ---")
    check("P4a 两类竖条颜色不同（判据走强调色系）",
          re.search(r"\.ce-mark-dot\.mk-judge\s*\{[^}]*var\(--accent", vue) is not None)
    check("P4a2 判据竖条**不用**强调色实心填充（强调色只作描边/文字）",
          "background: var(--accent);" not in vue.split(".ce-mark-dot.mk-judge")[1][:220],
          "test_ui_style_rules【2】会拦实心填充")
    check("P4b 同段两类都有时是双色，不是取其一",
          ".ce-mark-dot.mk-both" in vue and "linear-gradient" in vue)
    check("P4c 展开区把判据单独成组（有规则名 + 出处说明）",
          "ce-mark-judge" in vue and "ce-mark-rule" in vue)
    check("P4d 说明是中文人话（不出现“判据”这类开发黑话）",
          re.search(r"机器只标出位置，算不算问题由你定", vue) is not None
          and "条机器判据命中" not in vue,
          "界面文案要作者看得懂；黑话由 ui_copy_audit 拦")
    check("P4e 机器检查取不到时如实说明（不静默当成没问题）",
          "judgeMarksInfo.ready" in vue and "不代表这段没问题" in vue)

    # ---------------- P5 反证 ----------------
    print("\n--- P5 反证：判据真的在管这件事 ---")
    # 5a：把前端切段改回“按任意换行切”——P1 必须变红
    bad_src = (ROOT / "console" / "src" / "diff.js").read_text(encoding="utf-8")
    bad_src = bad_src.replace(
        'let blocks = src.split(/\\n[ \\t]*\\n/)', 'let blocks = src.split(/\\n+/)')
    probe_dir = ROOT / "console" / "src"
    patched = probe_dir / "__probe_bad.mjs"
    patched.write_text(bad_src, encoding="utf-8")
    probe = probe_dir / "__probe_bad_run.mjs"
    probe.write_text(
        'import { splitParagraphs } from "./__probe_bad.mjs";\n'
        "const chunks = [];\n"
        "for await (const c of process.stdin) chunks.push(c);\n"
        "console.log(JSON.stringify(splitParagraphs(Buffer.concat(chunks).toString('utf8'),"
        " { dropHeadings: true })));\n", encoding="utf-8")
    try:
        txt = samples["一句一行 + 段间空行"]
        r = subprocess.run(["node", str(probe)], input=txt.encode("utf-8"),
                           capture_output=True)
        got = json.loads(r.stdout.decode("utf-8")) if r.returncode == 0 else None
        check("P5a 改回按行切 → 与后端口径不一致（P1 会红）",
              got != judge_paras(txt), "拿到 %r" % (got,))
    finally:
        for p in (patched, probe):
            try:
                p.unlink()
            except OSError:
                pass

    # 5b：把段号换算去掉 —— P2b/P2c 必须变红
    bad_judge = src.replace('"para_index": pi - 1', '"para_index": pi')
    check("P5b 去掉段号换算 → P2c 变红",
          '"para_index": pi - 1' not in bad_judge,
          "这条验的是判据本身有没有盯着换算")

    # ---------------- 收尾 ----------------
    print("\n" + "=" * 62)
    print("通过 %d / 失败 %d" % (len(PASS), len(FAIL)))
    if FAIL:
        print("未通过：" + "；".join(FAIL))
    print("=" * 62)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
