# -*- coding: utf-8 -*-
"""素材子目录（P0，2026-12-27）回归。

以前：阶段 1 递归读子目录，但素材页只列顶层；两个子目录里同名文件在归一化
时都写 `stem.md`，后一个静默覆盖前一个；自动冲突检测只 glob 顶层。

现在：
| 编号 | 判据 |
|---|---|
| N1 | 归一化按相对路径拍平，同名不同目录不互相覆盖 |
| N2 | 素材列表递归列相对路径；可读/可写/可删 |
| N3 | 批量移动/删除/撤回保留子目录，且仍拒绝越界 |
| N4 | 自动冲突检测递归，冲突里带相对路径 |
"""
import shutil
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  → " + str(detail)[:200]) if detail else ""))


def _card(name, ability):
    return ("# 角色：%s\n\n> 来源：测试夹具\n\n## 基本信息\n\n- 能力：%s\n\n## 正文\n\n内容。\n"
            % (name, ability))


def main():
    from stage1_consolidate import scan_materials
    from utils.materials_manager import MaterialsManager
    from utils import materials_ops as ops
    from utils import material_state as ms
    from utils import material_ledger as ml

    tmp = Path(tempfile.mkdtemp(prefix="nf_nested_"))
    try:
        raw = tmp / "materials" / "raw"
        (raw / "地点").mkdir(parents=True)
        (raw / "角色").mkdir(parents=True)
        f1 = raw / "地点" / "阿甲.md"
        f2 = raw / "角色" / "阿甲.md"
        f1.write_text(_card("阿甲", "控火"), encoding="utf-8")
        f2.write_text(_card("阿甲", "控水"), encoding="utf-8")
        (raw / "顶层.md").write_text("顶层素材。\n", encoding="utf-8")

        print("\n[N1] 归一化不互相覆盖")
        norm = tmp / "normalized"
        manifest = scan_materials(str(raw), str(norm))
        by_rel = {m["rel"]: m for m in manifest if m.get("rel")}
        check("N1 三份素材都在清单", len(manifest) == 3, [m.get("rel") for m in manifest])
        check("N1 两份同名卡的归一化文件不同",
              by_rel["地点/阿甲.md"]["normalized"] != by_rel["角色/阿甲.md"]["normalized"],
              [by_rel[k]["normalized"] for k in ("地点/阿甲.md", "角色/阿甲.md")])
        a1 = Path(by_rel["地点/阿甲.md"]["normalized"]).read_text(encoding="utf-8")
        a2 = Path(by_rel["角色/阿甲.md"]["normalized"]).read_text(encoding="utf-8")
        check("N1 两份内容各自保存（不静默丢一份）", "控火" in a1 and "控水" in a2,
              (a1[:30], a2[:30]))
        check("N1 相对路径拍平后仍可读",
              "地点__阿甲" in Path(by_rel["地点/阿甲.md"]["normalized"]).name,
              by_rel["地点/阿甲.md"]["normalized"])

        print("\n[N2] 列表递归 + 读写")
        mm = MaterialsManager(raw)
        items = mm.list_materials()["items"]
        names = {x["name"] for x in items}
        check("N2 子目录文件进列表", {"地点/阿甲.md", "角色/阿甲.md", "顶层.md"} <= names, names)
        check("N2 子目录文件可读", "控火" in mm.read_content("地点/阿甲.md"))
        mm.save_content("地点/阿甲.md", _card("阿甲", "控火改"))
        check("N2 子目录文件可写", "控火改" in f1.read_text(encoding="utf-8"))
        try:
            mm.read_content("../evil.md")
            blocked = False
        except ValueError:
            blocked = True
        check("N2 越界读仍被拒", blocked)

        print("\n[N3] 批量移动/撤回保留子目录")
        ok, res = ops.move_many(tmp, ["地点/阿甲.md"], "scraps")
        check("N3 移动到碎片", ok and len(res.get("moved") or []) == 1, res)
        scraps_file = tmp / "materials" / "original_scraps" / "地点" / "阿甲.md"
        check("N3 目标仍是子目录相对路径", scraps_file.is_file(), res)
        ok2, res2 = ops.undo_last(tmp)
        check("N3 撤回回原目录", ok2 and f1.is_file(), res2)
        ok3, res3 = ops.delete_many(tmp, ["角色/阿甲.md"])
        check("N3 删除进回收站", ok3 and not f2.exists(), res3)
        ok4, res4 = ops.undo_last(tmp)
        check("N3 撤回删除", ok4 and f2.is_file(), res4)
        ok5, res5 = ops.move_many(tmp, ["../evil.md", "/abs.md", "C:\\x.md"], "scraps")
        check("N3 越界路径仍拒", len(res5.get("skipped") or []) == 3, res5.get("skipped"))

        print("\n[N4] 冲突检测递归 + 相对路径")
        cards = ms.collect_cards(raw)
        check("N4 两张同名卡都被读到", len([c for c in cards if c["name"] == "阿甲"]) == 2,
              [(c["name"], c["file"]) for c in cards])
        conf = ms.detect_conflicts(cards)
        review = [c for c in conf if c.get("severity") == "review"]
        check("N4 同名同期不同能力 → review",
              any(c["field"] == "能力" for c in review), conf)
        files = {v["file"] for c in review for v in (c.get("values") or [])}
        check("N4 冲突出处是相对路径（分得清两个阿甲）",
              {"地点/阿甲.md", "角色/阿甲.md"} <= files, files)
        counts = ml.conflict_counts(tmp)
        check("N4 冲突计数能落到两个文件",
              counts.get("地点/阿甲.md", 0) >= 1 and counts.get("角色/阿甲.md", 0) >= 1,
              counts)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n" + "=" * 70)
    print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    if FAIL:
        print("FAIL:", FAIL)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
