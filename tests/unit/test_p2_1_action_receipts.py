# -*- coding: utf-8 -*-
"""P2-1 统一动作回执 + canonical 清单判据（2026-12-30）。

判据：
  1. canonical 清单只记元数据（不复制正文）：refined > checked > raw，book_sha 稳定；
  2. 清单核对 fresh / stale（改一章即 stale，不冒充一致）；
  3. 动作回执写时间、操作者、目标、before/after hash、Δ、闸门状态、canonical 引用；
  4. 导出回执带 docx hash + PDF 页数留空声明（墨坊不直接导出 PDF）；
  5. import_docx 自动写动作回执与 canonical 清单；
  6. CLI canonical --build / --verify 与 action-receipts --json 可机读。
"""
import io
import json
import shutil
import subprocess
import sys
import tempfile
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


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           "  → " + str(detail)[:260] if detail else ""))


def _write(path, text):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def main():
    from utils import canonical_doc as CD
    from utils import action_receipt as AR

    print("=== 1. canonical 清单与核对 ===")
    tmp = Path(tempfile.mkdtemp(prefix="nf_p21_"))
    try:
        _write(tmp / "config" / "project.yaml",
               "book:\n  name: 测试书\n  chapters: 2\n")
        _write(tmp / "data" / "chapters" / "raw" / "01.md",
               "## 第1章 起风\n\n旧稿第一句。旧稿第二句。\n")
        _write(tmp / "data" / "chapters" / "refined" / "01.md",
               "## 第1章 起风\n\n润色后的第一句。润色后的第二句。\n")
        _write(tmp / "data" / "chapters" / "raw" / "02.md",
               "## 第2章 落雨\n\n第二章原稿。\n")
        man = CD.build_manifest(str(tmp))
        c1 = next(x for x in man["chapters"] if x["chapter"] == 1)
        check("清单只记元数据，不含正文全文（不是第二份稿）",
              "润色后的第一句" not in json.dumps(man, ensure_ascii=False)
              and c1.get("layer") == "refined")
        check("refined 优先于 raw", c1.get("path", "").endswith("refined/01.md"),
              c1.get("path"))
        check("全书 hash 由各章 hash 组成",
              man.get("book_sha256") and len(man["chapters"]) == 2,
              man.get("book_sha256"))
        p, _m = CD.write_manifest(str(tmp))
        check("清单落盘", p.is_file(), p)
        ver = CD.verify(str(tmp))
        check("未改动时 verify=fresh", ver.get("state") == "fresh", ver)
        _write(tmp / "data" / "chapters" / "refined" / "01.md",
               "## 第1章 起风\n\n又被改了一句。\n")
        ver2 = CD.verify(str(tmp))
        check("改一章后 verify=stale 且点名第 1 章",
              ver2.get("state") == "stale" and 1 in (ver2.get("changed") or []),
              ver2)
        check("stale 不冒充一致", ver2.get("state") != "fresh")

        print("\n=== 2. 动作回执字段 ===")
        CD.write_manifest(str(tmp))
        r1 = AR.record_file_change(
            str(tmp), action="chapter_save", target="data/chapters/refined/02.md",
            before_text="旧文一。旧文二。", after_text="新文一。新文二。新文三。",
            gate={"ok": True, "errors": [], "warnings": []},
            operator="作者", meta={"chapter": 2})
        rp = Path(r1["path"])
        check("回执落盘", rp.is_file(), rp)
        obj = json.loads(rp.read_text(encoding="utf-8"))
        check("回执含时间/操作者/目标",
              obj.get("at") and obj.get("operator") == "作者"
              and obj.get("target") == "data/chapters/refined/02.md", obj.get("target"))
        check("回执含 before/after hash 与 Δ",
              (obj.get("before") or {}).get("sha256")
              and (obj.get("after") or {}).get("sha256")
              and (obj.get("delta") or {}).get("hanzi", 0) > 2,
              obj.get("delta"))
        check("回执含闸门状态与 canonical 引用",
              (obj.get("gate") or {}).get("ok") is True
              and (obj.get("canonical") or {}).get("book_sha256"), obj.get("canonical"))
        check("latest 指向最近一份",
              (tmp / AR.LATEST_REL).is_file())

        ex = tmp / "output" / "书_完整版.docx"
        ex.parent.mkdir(parents=True, exist_ok=True)
        ex.write_bytes(b"fake-docx-bytes")
        r2 = AR.record_export(str(tmp), "书", ex, md_text="正文。",
                              gate={"ok": True, "errors": [], "warnings": ["w"]},
                              meta={"chapters": 2})
        o2 = json.loads(Path(r2["path"]).read_text(encoding="utf-8"))
        import hashlib
        check("导出回执 docx hash = 实际文件 hash",
              (o2.get("after") or {}).get("sha256")
              == hashlib.sha256(b"fake-docx-bytes").hexdigest(), o2.get("after"))
        check("PDF 页数未导出时明说为空+原因",
              (o2.get("meta") or {}).get("pdf_pages") is None
              and "PDF" in str((o2.get("meta") or {}).get("pdf_note") or ""),
              o2.get("meta"))
        lst = AR.list_receipts(str(tmp), limit=5)
        check("列表读回 ≥2 条回执", len(lst.get("receipts") or []) >= 2,
              len(lst.get("receipts") or []))

        print("\n=== 3. 外部 Word 导入自动写动作回执 ===")
        if HAS_DOCX:
            iroot = Path(tempfile.mkdtemp(prefix="nf_p21_imp_"))
            try:
                _write(iroot / "config" / "project.yaml",
                       "book:\n  name: 测试书\n  chapters: 2\n")
                _write(iroot / "data" / "chapters" / "refined" / "01.md",
                       "## 第1章 改章\n\n旧句甲。旧句乙。\n")
                doc = Document()
                for s in ("第1章 改章", "旧句甲。新句乙。新增句。",
                          "第2章 新章", "全新增的第二章句子。"):
                    doc.add_paragraph(s)
                src = iroot / "modified.docx"
                doc.save(str(src))
                import import_docx as ID
                r = ID.import_docx(src, tier="refined", root=iroot, yes=True,
                                   overwrite=True, interactive=False)
                check("导入成功", r.get("ok") is True, r.get("error"))
                ars = r.get("action_receipts") or []
                check("导入结果带 action_receipts 且文件真实存在",
                      len(ars) == 2 and all(Path(x.get("path") or "").is_file()
                                            for x in ars), ars)
                can = r.get("canonical") or {}
                check("导入后 canonical 清单更新", bool(can.get("book_sha256"))
                      and Path(can.get("path") or "").is_file(), can)
            finally:
                shutil.rmtree(iroot, ignore_errors=True)
        else:
            print("  [SKIP] 缺 python-docx，导入用例不执行")

        print("\n=== 4. CLI ===")
        c = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "nfctl.py"),
             "--root", str(tmp), "canonical", "--build", "--json"],
            capture_output=True, text=True, encoding="utf-8", timeout=120)
        check("CLI canonical --build 退出 0", c.returncode == 0, c.stderr[-160:])
        try:
            o = json.loads(c.stdout)
            check("CLI canonical --build 返回 book_sha256",
                  bool((o.get("manifest") or {}).get("book_sha256")))
        except Exception as exc:                              # noqa: BLE001
            check("CLI canonical JSON 可解析", False, "%s: %s" % (exc, c.stdout[:160]))
        c2 = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "nfctl.py"),
             "--root", str(tmp), "canonical", "--verify", "--json"],
            capture_output=True, text=True, encoding="utf-8", timeout=120)
        check("CLI canonical --verify 可机读", c2.returncode in (0, 1)
              and "state" in c2.stdout, c2.stdout[:120])
        c3 = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "nfctl.py"),
             "--root", str(tmp), "action-receipts", "--limit", "5", "--json"],
            capture_output=True, text=True, encoding="utf-8", timeout=120)
        check("CLI action-receipts 退出 0", c3.returncode == 0, c3.stderr[-160:])
        try:
            o3 = json.loads(c3.stdout)
            check("CLI action-receipts 带 receipts",
                  len(o3.get("receipts") or []) >= 2)
        except Exception as exc:                              # noqa: BLE001
            check("CLI action-receipts JSON 可解析", False,
                  "%s: %s" % (exc, c3.stdout[:160]))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print()
    print("test_p2_1_action_receipts: %d passed, %d failed" % (len(PASS), len(FAIL)))
    raise SystemExit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
