# -*- coding: utf-8 -*-
"""P1-3 句子级改稿审计判据（2026-12-30）。

覆盖：
  1. 句级对齐：逐字保留 / 改写 / 新增 / 删除，且**合并**与**拆分**不按纯删除算、
     移动句标“移动”；段落级旧字段（changes/attributions/criteria）保持兼容；
  2. §2 账：OB35 核心读数（逐字保留 10.4%、新句 73.8%、第三章 +39.6%）在
     自造固定夹具上可复算；章级/句级/6-gram 复读指标齐全；
  3. .docx 输入、过程稿目录序列、识别“下一轮几乎整轮回退”（相似度 0.99+）；
  4. 改稿回执：自动落 data/review（手改/导入钩子），供写作任务书/声纹画像/
     回归锚候选消费；CLI --series 可机读；
  5. 夹具不用任何真实书稿文本；OB35 只登记数字基线（见 test_ob35_baseline）。
"""
import io
import json
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

PASS, FAIL = [], []
HAS_DOCX = True
try:
    from docx import Document
except Exception:                                              # noqa: BLE001
    HAS_DOCX = False

# OB35 报告 §2.3 / §2.2 / §2.6 的固定基线（真实书稿不进仓库）
OB35_BASELINE = {
    "exact_retention_after": 0.104,
    "new_ratio_after": 0.738,
    "chapter_3_delta_pct": 39.6,
    "blacklist_revert_ratio": 0.9998,
}


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  → " + str(detail)[:260]) if detail else ""))


def _write(path, text):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def _mk_docx(path, paras):
    doc = Document()
    for s in paras:
        doc.add_paragraph(s)
    doc.save(str(path))
    return path


def _core_fixture():
    """100 句旧稿 / 100 句新稿：10 逐字 + 16 改写 + 74 新（旧稿另有 74 删除）。"""
    old_chars = "甲乙丙丁戊己庚辛壬癸子丑寅卯未申酉戌亥"
    new_chars = "天地玄黄宇宙洪荒日月盈昃宿列张寒来暑往秋收冬藏"
    old = []
    for i in range(100):
        a = old_chars[i % len(old_chars):] + old_chars[:i % len(old_chars)]
        b = old_chars[(i * 3) % len(old_chars):] + old_chars[:(i * 3) % len(old_chars)]
        old.append("".join((a + b)[:12]) + "。")
    after = old[:10]
    for i in range(10, 26):
        s = old[i]
        # 改一个字（保持高相似度，但不等同）
        after.append(s[:-2] + old_chars[(i + 1) % len(old_chars)] + "。")
    for i in range(74):
        s = "".join(new_chars[(i + k) % len(new_chars)] for k in range(12))
        after.append(s + "。")
    return "\n\n".join(old), "\n\n".join(after)


def main():
    from utils import rewrite_audit as RA

    print("=== 1. 句级合并 / 拆分 / 移动（不误报纯删除） ===")
    b_merge = "他停好车。他走进楼里。他按下电梯。"
    a_merge = "他停好车，走进楼里，按下电梯。"
    r = RA.audit(b_merge, a_merge, name="合并")
    sa = r.get("sentence_audit") or {}
    check("三句合一 → 合并 ≥1", sa.get("merged_count", 0) >= 1,
          (sa.get("merged_count"), sa.get("removed_before")))
    check("合并不按纯删除算（旧句 0 删除）", sa.get("removed_before", 1) == 0,
          sa.get("removed_before"))
    check("合并不按纯新增算（新句 0 新增）", sa.get("new_after", 1) == 0,
          sa.get("new_after"))

    b_split = "她推开门，看见桌上的灯已经灭了。"
    a_split = "她推开门。看见桌上的灯已经灭了。"
    r = RA.audit(b_split, a_split, name="拆分")
    sa = r.get("sentence_audit") or {}
    check("一句拆二 → 拆分 ≥1", sa.get("split_count", 0) >= 1,
          (sa.get("split_count"), sa.get("new_after")))
    check("拆分不按纯删除算", sa.get("removed_before", 1) == 0,
          sa.get("removed_before"))

    b_move = "老周把伞靠在门边。她把炉火拨亮。雨在窗外落了一夜。"
    a_move = "她把炉火拨亮。老周把伞靠在门边。雨在窗外落了一夜。"
    r = RA.audit(b_move, a_move, name="移动")
    sa = r.get("sentence_audit") or {}
    check("换位一句 → 移动 ≥1", sa.get("moved_count", 0) >= 1,
          sa.get("moved_count"))
    check("移动句仍算逐字保留", sa.get("exact_after", 0) == 3,
          sa.get("exact_after"))

    print("\n=== 2. §2 账：OB35 核心读数（自造固定夹具） ===")
    before, after = _core_fixture()
    r = RA.audit(before, after, name="OB35 核心读数夹具")
    sa = r.get("sentence_audit") or {}
    check("新稿逐字保留 ≈ 10.4%%（实 %.1f%%）"
          % (sa.get("exact_ratio_after", 0) * 100),
          abs(sa.get("exact_ratio_after", 0) - OB35_BASELINE["exact_retention_after"]) <= 0.01,
          sa.get("exact_ratio_after"))
    check("新稿新句占比 ≈ 73.8%%（实 %.1f%%）"
          % (sa.get("new_ratio_after", 0) * 100),
          abs(sa.get("new_ratio_after", 0) - OB35_BASELINE["new_ratio_after"]) <= 0.01,
          sa.get("new_ratio_after"))
    check("旧稿删除/改写/新句计数齐全",
          sa.get("before_count") == 100 and sa.get("after_count") == 100
          and sa.get("removed_before", 0) == 74
          and sa.get("rewrite_after") == 16, sa)
    m_b, m_a = r["metrics"]["before"], r["metrics"]["after"]
    check("§2 指标含段长中位/P90、单句成段、对白字符/段占比、6-gram",
          all(k in m_b and k in m_a for k in (
              "para_len_median", "para_len_p90", "single_sentence_para_ratio",
              "dialogue_char_ratio", "dialogue_para_ratio", "top_6grams")),
          sorted(set(m_b) - set(m_a)))

    print("\n=== 3. 第三章 +39.6% / .docx / 过程稿序列回退 ===")
    cb = "## 第1章 甲\n\n" + "甲" * 100 + "\n\n## 第3章 丙\n\n" + "丙" * 250
    ca = "## 第1章 甲\n\n" + "甲" * 100 + "\n\n## 第3章 丙\n\n" + "丙" * 349
    r3 = RA.audit(cb, ca, name="章级")
    ch3 = next((x for x in r3.get("chapter_stats") or [] if x["chapter"] == 3), {})
    check("第三章增幅 ≈ +39.6%%（实 %s%%）" % ch3.get("delta_pct"),
          ch3.get("delta_pct") is not None
          and abs(float(ch3["delta_pct"]) - OB35_BASELINE["chapter_3_delta_pct"]) <= 0.2,
          ch3)

    tmp = Path(tempfile.mkdtemp(prefix="nf_p13_"))
    try:
        if HAS_DOCX:
            db = _mk_docx(tmp / "old.docx", ["把伞收了。雨还在下。", "她走进巷子。"])
            da = _mk_docx(tmp / "new.docx", ["把伞收了。雨还在下。", "她走进巷子。巷口有人等她。"])
            tb, fb = RA.read_source(str(db))
            ta, fa = RA.read_source(str(da))
            check(".docx 可直接读（旧/新两份都有文本）", bool(tb.strip()) and bool(ta.strip()))
            rd = RA.audit(tb, ta, name="docx")
            check("docx 对比产出句级审计", rd.get("sentence_audit", {}).get("after_count", 0) >= 1)
        else:
            print("  [SKIP] 缺 python-docx，.docx 用例不执行")

        # 过程稿序列：A → B（大改）→ C（几乎回到 A）
        A = "\n\n".join("第%d段写的是雨和风，还有一盏灯。" % i * 2 for i in range(1, 21))
        B = A.replace("雨和风", "铁和火").replace("一盏灯", "一面墙")
        C = A + "。"
        _write(tmp / "series" / "01.md", A)
        _write(tmp / "series" / "02.md", B)
        _write(tmp / "series" / "03.md", C)
        ser = RA.audit_series(str(tmp / "series"), name="序列")
        check("过程稿序列 2 轮", ser.get("round_count") == 2, ser.get("round_count"))
        check("识别下一轮几乎整轮回退（相似度 ≥0.99）",
              ser.get("revert_count", 0) == 1
              and ser["reverts"][0]["ratio"] >= 0.99, ser.get("reverts"))
        if ser.get("reverts"):
            check("回退相似度固定在 0.9998 附近（实 %.4f）"
                  % ser["reverts"][0]["ratio"],
                  abs(ser["reverts"][0]["ratio"]
                      - OB35_BASELINE["blacklist_revert_ratio"]) <= 0.005,
                  ser["reverts"][0]["ratio"])
        check("序列累计编辑量 >0", ser.get("total_edit_volume", 0) > 0)

        print("\n=== 4. 回执落盘 + 学习回路 ===")
        rc = RA.receipt_from_text(
            tmp, "旧的机器句子一。留着的句子二。", "留着的句子二。",
            source="测试手改", chapter=1, name="第1章 手改")
        check("回执自动写到 data/review/rewrite_receipts",
              rc and Path(rc["path"]).is_file(), rc and rc.get("path"))
        rcp = Path(rc["path"])
        obj = json.loads(rcp.read_text(encoding="utf-8"))
        check("回执有 how_much / what / rework / next_rules",
              all(k in obj for k in ("how_much", "what", "rework", "next_rules")))
        check("回执含 anchor_candidates / negative_sentences",
              "anchor_candidates" in obj and "negative_sentences" in obj)
        check("最近一份回执写到 data/review/rewrite_latest.json",
              (tmp / "data" / "review" / "rewrite_latest.json").is_file())
        digest = RA.learning_digest(str(tmp))
        check("学习回路 digest 有 receipts/负句/锚候选",
              digest.get("receipts") and digest.get("negative_sentences")
              and digest.get("anchor_candidates"), digest)
        pb = RA.prompt_block(str(tmp))
        check("写作注入块含改稿回执与负样本", "改稿回执" in pb and "负样本" in pb, len(pb))
        check("声纹可拿到回执负样本", bool(RA.negative_for_voice(str(tmp))))

        print("\n=== 5. 外部 Word 导入自动回执 ===")
        iroot = Path(tempfile.mkdtemp(prefix="nf_p13_imp_"))
        try:
            (iroot / "config").mkdir(parents=True)
            _write(iroot / "config" / "project.yaml",
                   "book:\n  name: 测试书\n  chapters: 2\n")
            _write(iroot / "data" / "chapters" / "refined" / "01.md",
                   "## 第1章 改章\n\n旧句甲。旧句乙。\n")
            src = _mk_docx(iroot / "modified.docx",
                           ["第1章 改章", "旧句甲。新句乙。新增句。",
                            "第2章 新章", "全新增的第二章句子。"])
            import import_docx as ID
            r = ID.import_docx(src, tier="refined", root=iroot, yes=True,
                               overwrite=True, interactive=False)
            check("导入成功", r.get("ok") is True and r.get("status") == "written",
                  (r.get("status"), r.get("error")))
            rrs = r.get("rewrite_receipts") or []
            check("导入结果带 rewrite_receipts", bool(rrs), rrs)
            check("回执文件真实落盘",
                  bool(rrs) and all(Path(x.get("path") or "").is_file()
                                    for x in rrs), rrs)
        finally:
            shutil.rmtree(iroot, ignore_errors=True)

        print("\n=== 6. CLI --series / --json ===")
        c = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "nfctl.py"),
             "rewrite-audit", "--series", str(tmp / "series"), "--json"],
            capture_output=True, text=True, encoding="utf-8", timeout=180)
        check("CLI --series 退出 0", c.returncode == 0, c.stderr[-200:])
        try:
            payload = json.loads(c.stdout)
            check("CLI --series JSON 带 rounds/reverts",
                  payload.get("round_count") == 2 and payload.get("reverts") is not None)
        except Exception as exc:                              # noqa: BLE001
            check("CLI --series JSON 可解析", False, "%s: %s" % (exc, c.stdout[:200]))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print()
    print("test_p1_3_rewrite_audit: %d passed, %d failed" % (len(PASS), len(FAIL)))
    raise SystemExit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
