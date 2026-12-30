# -*- coding: utf-8 -*-
"""外部 Word 修改导入（P0-3 第五刀，2026-12-30）判据。

覆盖：
  1. 文件占用检测：发现 Word 锁文件 / 不可读写 -> 拒绝导入，0 写入；
  2. 句级 diff（preview 也给）：changed / added / removed 带前后句；
  3. 真导入：变成新基线 + `data/canon/imports/<id>.json` 逐句变更记录；
  4. 给新/改句打来源：老章改句=作者改动，新章=作者原稿；
  5. 输入 docx 一个字节不动；导入器结果可 JSON 序列化。
"""
import hashlib
import io
import json
import shutil
import sys
import tempfile
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from import_docx import _busy_reasons, import_docx  # noqa: E402
from utils import provenance as pv  # noqa: E402

PASS, FAIL = [], []
HAS_DOCX = True
try:
    from docx import Document
except Exception:                                              # noqa: BLE001
    HAS_DOCX = False


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  → " + str(detail)[:240]) if detail else ""))


def make_docx(path):
    doc = Document()
    doc.add_paragraph("第1章 改章")
    doc.add_paragraph("旧句甲。新句乙。新增句。")
    doc.add_paragraph("第2章 新章")
    doc.add_paragraph("全新增的第二章句子。")
    doc.save(str(path))
    return path


def main():
    print("=== 外部 Word 修改导入 ===")
    if not HAS_DOCX:
        print("  [SKIP] 环境缺 python-docx，未执行")
        return 0
    tmp = Path(tempfile.mkdtemp(prefix="nf_docxdiff_"))
    try:
        (tmp / "config").mkdir(parents=True)
        (tmp / "config" / "project.yaml").write_text(
            "book:\n  name: 测试书\n  chapters: 2\n", encoding="utf-8")
        (tmp / "data" / "chapters" / "refined").mkdir(parents=True)
        (tmp / "data" / "chapters" / "refined" / "01.md").write_text(
            "## 第1章 改章\n\n旧句甲。旧句乙。\n", encoding="utf-8")
        src = make_docx(tmp / "modified.docx")
        before = src.read_bytes()

        print("=== 1. 文件占用检测 ===")
        lock1 = tmp / ("~$" + src.name)
        lock1.write_text("owner", encoding="utf-8")
        check("发现 Word 锁文件 -> busy 原因", bool(_busy_reasons(src)))
        r_busy = import_docx(src, tier="refined", root=tmp, yes=True,
                             overwrite=True, preview_only=False, interactive=False)
        check("占用 -> 拒绝导入（status=file_busy）",
              r_busy.get("ok") is False and r_busy.get("status") == "file_busy", r_busy)
        check("占用时 0 写入（没有生成 02.md）",
              not (tmp / "data" / "chapters" / "refined" / "02.md").exists())
        lock1.unlink()
        check("锁文件移除后不再 busy", _busy_reasons(src) == [], _busy_reasons(src))

        print("=== 2. preview：只读 + 句级差异预览 ===")
        r_prev = import_docx(src, tier="refined", root=tmp, preview_only=True,
                             yes=False, interactive=False)
        check("preview ok/status=preview",
              r_prev.get("ok") is True and r_prev.get("status") == "preview", r_prev)
        check("preview 不写文件", not (tmp / "data" / "chapters" / "refined" / "02.md").exists())
        cp = r_prev.get("changes_preview") or []
        check("preview 带逐章差异", len(cp) == 2, len(cp))
        c1 = cp[0]
        kinds = {x.get("kind") for x in (c1.get("changes") or [])}
        check("差异含 changed/add",
              "changed" in kinds and "added" in kinds, kinds)
        pair = [(x.get("before"), x.get("after")) for x in c1.get("changes") or []
                if x.get("kind") == "changed"]
        check("changing 句带前后句", ("旧句乙。", "新句乙。") in pair, pair)
        check("未见章标题噪声（标题不当句）",
              all("改章" not in str(x.get("before") or "") and "改章" not in str(x.get("after") or "")
                  for x in c1.get("changes") or []), c1.get("changes"))

        print("=== 3. 真导入：新基线 + 变更记录 + 来源标签 ===")
        r = import_docx(src, tier="refined", root=tmp, yes=True,
                        overwrite=True, interactive=False)
        check("导入成功", r.get("ok") is True and r.get("status") == "written", r.get("error"))
        check("新章落盘", (tmp / "data" / "chapters" / "refined" / "02.md").is_file())
        logp = r.get("change_log")
        check("返回变更记录路径", bool(logp), logp)
        lp = tmp / str(logp or "")
        check("变更记录文件在", lp.is_file(), lp)
        if lp.is_file():
            jd = json.loads(lp.read_text(encoding="utf-8"))
            check("记录含 docx sha + snapshot + 两章",
                  jd.get("docx_sha256") == hashlib.sha256(before).hexdigest()
                  and jd.get("snapshot_id") and len(jd.get("chapters") or []) == 2, jd.keys())
            c1j = jd["chapters"][0]
            check("第1章 old_missing=false 且 counts 有变化",
                  c1j.get("old_missing") is False
                  and (c1j.get("counts") or {}).get("changed", 0) >= 1,
                  c1j.get("counts"))
            c2j = jd["chapters"][1]
            check("第2章 old_missing=true", c2j.get("old_missing") is True, c2j.get("old_missing"))
        check("输入 docx 零写入", src.read_bytes() == before)
        check("结果可 JSON 序列化（不含 chapters 大字段）",
              isinstance(json.dumps({k: v for k, v in r.items() if k != "chapters"},
                                    ensure_ascii=False), str))

        led = pv.load(tmp)
        check("来源账落盘", led["ok"] and led["exists"], led.get("error"))
        ent1 = (led["chapters"].get("1") or {})
        src1 = {e.get("source") for e in ent1.values()}
        check("第1章新/改句来源=作者改动", pv.SOURCE_AUTHOR_EDIT in src1, src1)
        ent2 = (led["chapters"].get("2") or {})
        src2 = {e.get("source") for e in ent2.values()}
        check("第2章新章来源=作者原稿", pv.SOURCE_AUTHOR_ORIGINAL in src2, src2)
        res2 = pv.summarize(str(tmp), 2)
        check("新章逐句可读且全为作者原稿",
              res2.get("ok") and all(x["source"] == pv.SOURCE_AUTHOR_ORIGINAL
                                     for x in res2["sentences"]), res2)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print()
    print("test_import_docx_diff: %d passed, %d failed" % (len(PASS), len(FAIL)))
    raise SystemExit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
