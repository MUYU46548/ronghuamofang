# -*- coding: utf-8 -*-
"""`utils/facts` 判据：事实依据注入（materials/facts/）。

    python tests/unit/test_facts.py
"""
from __future__ import annotations

import io
import shutil
import sys
import tempfile
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from utils import facts as F                                        # noqa: E402

OK, BAD, FAILS = 0, 0, []


def check(name, cond, detail=""):
    global OK, BAD
    if cond:
        OK += 1
        print(f"  [PASS] {name}")
    else:
        BAD += 1
        FAILS.append(name)
        print(f"  [FAIL] {name}" + (f"  -> {detail}" if detail else ""))


def mkroot():
    d = Path(tempfile.mkdtemp(prefix="nf_facts_"))
    (d / "materials" / "facts").mkdir(parents=True)
    return d


def main():
    print("=" * 68)
    print("  事实依据注入（facts）")
    print("=" * 68)

    # ---------------------------------------------------------------- F1 空目录
    print("\n[F1] 没有事实清单时：返回空串，不占上下文")
    root = mkroot()
    try:
        text, st = F.block(root=str(root))
        check("F1 空目录 → 空串", text == "", repr(text[:50]))
        check("F1 stats 报 0 份", st.get("files") == 0, st)
        check("F1 没有任何注入", st.get("injected") == [], st)
    finally:
        shutil.rmtree(root, ignore_errors=True)

    # ---------------------------------------------------------------- F2 目录都不存在
    print("\n[F2] 连 materials/facts 目录都没有：也必须是空串（不是异常）")
    d = Path(tempfile.mkdtemp(prefix="nf_facts2_"))
    try:
        text, st = F.block(root=str(d))
        check("F2 目录不存在 → 空串", text == "", repr(text[:50]))
        check("F2 不报错", st.get("injected") == [], st)
    finally:
        shutil.rmtree(d, ignore_errors=True)

    # ---------------------------------------------------------------- F3 正常注入
    print("\n[F3] 有内容时注入，且带“必须照它”的说明")
    root = mkroot()
    try:
        fdir = root / "materials" / "facts"
        (fdir / "民国医疗.md").write_text(
            "1. 那时青霉素叫“盘尼西林”，1944 年才进中国，且极贵。\n"
            "2. 中医坐堂不收挂号费，药钱单独算。\n", encoding="utf-8")
        (fdir / "地理.md").write_text(
            "从县城到省城，走官道七天，坐船四天。\n", encoding="utf-8")
        text, st = F.block(root=str(root))
        check("F3 有内容", bool(text.strip()), text[:60])
        check("F3 两份都注入", len(st.get("injected") or []) == 2, st)
        check("F3 主题名进了正文", "民国医疗" in text and "地理" in text, text[:120])
        check("F3 内容真的在里面",
              "盘尼西林" in text and "官道" in text, text[:300])
        check("F3 带“不许按训练印象改”的约束",
              "不许按训练印象改" in text, text[:200])
        check("F3 chars 记了实际字数", st.get("chars", 0) > 30, st)
    finally:
        shutil.rmtree(root, ignore_errors=True)

    # ---------------------------------------------------------------- F4 只读 .md/.txt
    print("\n[F4] 只收 .md/.txt（不认的东西不注入，也不报错）")
    root = mkroot()
    try:
        fdir = root / "materials" / "facts"
        (fdir / "好.md").write_text("这条要生效", encoding="utf-8")
        (fdir / "也算.txt").write_text("这条也要生效", encoding="utf-8")
        (fdir / "脚本.py").write_text("print('不该被读')", encoding="utf-8")
        (fdir / "图片.png").write_bytes(b"\x89PNG\r\n")
        text, st = F.block(root=str(root))
        check("F4 只认两份", st.get("files") == 2, st)
        check("F4 .py 内容没进正文", "不该被读" not in text, text[:200])
        check("F4 .md/.txt 都进了", "这条要生效" in text and "这条也要生效" in text,
              text[:200])
    finally:
        shutil.rmtree(root, ignore_errors=True)

    # ---------------------------------------------------------------- F5 预算
    print("\n[F5] 超预算必须截断并**说出来**（不许静默少注入）")
    root = mkroot()
    try:
        fdir = root / "materials" / "facts"
        big = "字" * (F.MAX_FILE_CHARS + 500)
        (fdir / "超大.md").write_text(big, encoding="utf-8")
        text, st = F.block(root=str(root))
        check("F5 单份超限被截断（正文不超上限太多）",
              len(text) < F.MAX_FILE_CHARS + 600, len(text))
        check("F5 截断被记进 stats", bool(st.get("truncated")), st)
        check("F5 截断原因是人话",
              any("截断" in str(t.get("why")) for t in st.get("truncated") or []),
              st.get("truncated"))

        # 合计超限：多份加起来超过 MAX_TOTAL_CHARS
        (fdir / "超大.md").unlink()
        n = (F.MAX_TOTAL_CHARS // 2000) + 3
        for i in range(n):
            (fdir / ("块%02d.md" % i)).write_text("甲" * 3000, encoding="utf-8")
        text2, st2 = F.block(root=str(root))
        check("F5 合计超预算时不撑爆（正文受上限约束）",
              len(text2) <= F.MAX_TOTAL_CHARS + 400, len(text2))
        check("F5 装不下的被记下来", bool(st2.get("truncated")), st2.get("truncated"))
    finally:
        shutil.rmtree(root, ignore_errors=True)

    # ---------------------------------------------------------------- F6 不写盘
    print("\n[F6] 只读：不往 materials/ 写任何东西")
    root = mkroot()
    try:
        fdir = root / "materials" / "facts"
        (fdir / "a.md").write_text("内容", encoding="utf-8")
        before = sorted(p.name for p in fdir.iterdir())
        F.block(root=str(root))
        F.scan(root=str(root))
        after = sorted(p.name for p in fdir.iterdir())
        check("F6 目录里没多出文件", before == after, (before, after))
        check("F6 文件内容没被改",
              (fdir / "a.md").read_text(encoding="utf-8") == "内容")
    finally:
        shutil.rmtree(root, ignore_errors=True)

    # ---------------------------------------------------------------- F7 与 skills 分开
    print("\n[F7] 事实与技法走两个模块（别混成一份）")
    src = (ROOT / "scripts" / "stage4_writing.py").read_text(encoding="utf-8")
    check("F7 stage4 有独立的 _facts_block", "def _facts_block" in src)
    check("F7 writing_rules 里 facts 与 skills 都在",
          "_facts_block()" in src and '_writing_skills_block("write")' in src,
          src[:100])
    # 顺序：事实在技法之前（先说不许违背什么，再说怎么写）
    i_f = src.find("+ _facts_block()")
    i_s = src.find('+ _writing_skills_block("write")')
    check("F7 事实排在技法前面", 0 < i_f < i_s, (i_f, i_s))

    # ---------------------------------------------------------------- F8 真跑注入路径
    print("\n[F8] 真跑 stage4 的注入路径（不是只查字面）")
    import os
    import stage4_writing as S4        # 先在**外面**导入 —— 下面两段都要用
    root = mkroot()
    (root / "materials" / "facts" / "民国医疗.md").write_text(
        "- 那时青霉素叫“盘尼西林”，1944 年才进中国，且极贵\n", encoding="utf-8")
    old = os.getcwd()
    try:
        # stage4 用相对路径读 materials/facts，所以要切到工作区跑
        os.chdir(root)
        text, st = F.block()
        check("F8 相对路径下读得到（stage4 就是这么调的）",
              bool(text.strip()) and "盘尼西林" in text, repr(text[:60]))

        blk = S4._facts_block()
        check("F8 stage4._facts_block() 真的带出内容",
              "盘尼西林" in blk, repr(blk[:80]))
    finally:
        os.chdir(old)
        shutil.rmtree(root, ignore_errors=True)

    # 没有 facts 目录时，stage4 包装函数必须返回空串且不炸
    d = Path(tempfile.mkdtemp(prefix="nf_facts_none_"))
    (d / "materials").mkdir(parents=True)
    try:
        os.chdir(d)
        blk2 = S4._facts_block()
        check("F8 没有 facts 目录 → 空串（不影响写作）", blk2 == "", repr(blk2[:40]))
    finally:
        os.chdir(old)
        shutil.rmtree(d, ignore_errors=True)

    # ---------------------------------------------------------------- F9 确定性（缓存友好）
    print("\n[F9] 同样的盘上内容 → 同样的输出（提示词前缀缓存要靠这个）")
    root = mkroot()
    try:
        fdir = root / "materials" / "facts"
        for name in ("丙.md", "甲.md", "乙.md"):
            (fdir / name).write_text("内容" + name, encoding="utf-8")
        t1, _ = F.block(root=str(root))
        t2, _ = F.block(root=str(root))
        check("F9 连续两次调用输出完全一致", t1 == t2, (len(t1), len(t2)))
        # 顺序由**文件名**决定，不是目录遍历顺序（后者在 Windows 上不保证稳定）。
        # 具体是 Python 默认的 str 排序 = Unicode 码点序：
        #   丙 U+4E19 < 乙 U+4E59 < 甲 U+7532
        # 所以实际顺序是 丙 → 乙 → 甲。**这不是我一开始以为的按拼音/笔画**，
        # 但判据只要求"确定且可复现"，不要求"符合人类直觉的排序"——
        # 缓存看的是"同输入同输出"，不是"排序好不好看"。
        i_jia = t1.find("甲")
        i_yi = t1.find("乙")
        i_bing = t1.find("丙")
        check("F9 顺序按文件名（码点序：丙<乙<甲）稳定",
              0 < i_bing < i_yi < i_jia, (i_bing, i_yi, i_jia))
        # 改一个文件 → 输出必须变（否则说明读了缓存/没读到）
        (fdir / "甲.md").write_text("换过的内容", encoding="utf-8")
        t3, _ = F.block(root=str(root))
        check("F9 文件变了输出也变（真读盘，不是缓存）",
              t3 != t1 and "换过的内容" in t3, t3[-60:])
    finally:
        shutil.rmtree(root, ignore_errors=True)

    # ---------------------------------------------------------------- F10 文档不算事实
    print("\n[F10] README / 说明 这类文档不算事实（否则每章都在讲怎么用）")
    root = mkroot()
    try:
        fdir = root / "materials" / "facts"
        (fdir / "README.md").write_text(
            "# 这个目录怎么用\n\n放事实清单，一行一条……", encoding="utf-8")
        (fdir / "民国医疗.md").write_text("青霉素很贵", encoding="utf-8")
        text, st = F.block(root=str(root))
        check("F10 README 没被当成事实注入",
              "这个目录怎么用" not in text, text[:200])
        check("F10 真的事实还在", "青霉素很贵" in text, text[:200])
        check("F10 只算一份",
              st.get("files") == 1 and st.get("injected") == ["民国医疗"], st)

        # 只有 README 时必须返回空串（不是"注入一份使用说明"）
        (fdir / "民国医疗.md").unlink()
        text2, st2 = F.block(root=str(root))
        check("F10 只有 README 时输出空串", text2 == "", repr(text2[:60]))
        check("F10 stats 报 0 份", st2.get("files") == 0, st2)
    finally:
        shutil.rmtree(root, ignore_errors=True)

    print("\n" + "=" * 68)
    print("  通过 %d / 失败 %d" % (OK, BAD))
    for f in FAILS:
        print("   x " + f)
    print("=" * 68)
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
