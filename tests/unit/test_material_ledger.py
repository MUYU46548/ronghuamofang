# -*- coding: utf-8 -*-
"""素材台账（P0，2026-12-27）回归 —— 身份/判否/历史/回执覆盖。

## 钉什么

| 编号 | 判据 |
|---|---|
| L1 | 同一内容 sha256 相同；改名/移动不丢判定 |
| L2 | 改内容 → 新 hash → 旧否决不再生效（不静默沿用） |
| L3 | 否决必须写理由；无理由拒收 |
| L4 | 批量 adopt/uncertain/reject/clear；历史只追加 |
| L5 | 重复提交同状态同理由 = skipped（幂等） |
| L6 | 回执把 status 挂到文件行；零产出/被否决仍在设定集分别点出 |
| L7 | 台账损坏要 WARN，并在下次写前备份（不静默抹掉） |
| L8 | 覆盖匹配先精确后兜底；source 匹配不上算 untraced，不是“没问题” |

用法：python tests/unit/test_material_ledger.py（零 LLM、零网络）
"""
import contextlib
import io
import json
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
                           ("  → " + str(detail)[:220]) if detail else ""))


def _sha(p):
    from utils.material_ledger import sha256_file
    return sha256_file(p)


def main():
    from utils import material_ledger as ml
    from utils.materials_manager import MaterialsManager

    tmp = Path(tempfile.mkdtemp(prefix="nf_ledger_"))
    try:
        raw = tmp / "materials" / "raw"
        raw.mkdir(parents=True)
        a = raw / "甲.md"
        b = raw / "乙.md"
        a.write_text("# 角色：甲\n\n正文甲。\n", encoding="utf-8")
        b.write_text("# 角色：乙\n\n正文乙。\n", encoding="utf-8")
        sha_a, sha_b = _sha(a), _sha(b)

        print("\n[L1] 身份 = 内容 sha256；改名不丢")
        check("L1 sha256 与内容一致", sha_a == _sha(a) and len(sha_a) == 64)
        r = ml.decide(tmp, [sha_a], "reject", "不要用甲", names={sha_a: "甲.md"})
        check("L1 否决写入成功", r.get("ok") and r.get("changed") == 1, r)
        check("L1 rejected_hashes 命中", sha_a in ml.rejected_hashes(tmp))
        moved = raw / "分类" / "甲.md"
        moved.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(a), str(moved))
        rows = MaterialsManager(raw).list_materials()["items"]
        got = next((x for x in rows if x["name"] == "分类/甲.md"), None)
        check("L1 改名后仍是同一 sha", bool(got) and got["sha256"] == sha_a, got)
        ann = ml.annotate_rows(tmp, rows)
        got2 = next((x for x in ann["items"] if x["name"] == "分类/甲.md"), None)
        check("L1 改名后判定跟着内容走（仍是否决）",
              bool(got2) and got2["state"] == "rejected",
              got2 and (got2["state"], got2["state_reason"]))

        print("\n[L2] 改内容 → 旧否决失效")
        moved.write_text("# 角色：甲\n\n这是改过的新正文。\n", encoding="utf-8")
        sha_new = _sha(moved)
        check("L2 改内容得到新 sha", sha_new != sha_a)
        check("L2 新内容不在 rejected_hashes（旧否决不沿用）",
              sha_new not in ml.rejected_hashes(tmp))
        ann2 = ml.annotate_rows(tmp, MaterialsManager(raw).list_materials()["items"])
        row2 = next((x for x in ann2["items"] if x["name"] == "分类/甲.md"), None)
        check("L2 新内容默认未判", bool(row2) and row2["state"] == "undecided",
              row2 and row2["state"])

        print("\n[L3] 否决必须有理由")
        bad = ml.decide(tmp, [sha_b], "reject", "")
        check("L3 无理由 reject 被拒", bad.get("ok") is False and "理由" in bad.get("error", ""),
              bad)
        check("L3 被拒时不产生状态", sha_b not in ml.rejected_hashes(tmp))

        print("\n[L4] 批量 + 只追加历史")
        shas = [sha_a, sha_b]
        r4 = ml.decide(tmp, shas, "uncertain", "先挂着",
                       names={sha_a: "甲.md", sha_b: "乙.md"})
        check("L4 两篇一次写", r4.get("changed") == 2, r4)
        led = ml.load(tmp)
        hist = (led["entries"][sha_b].get("history") or [])
        check("L4 之前没有记录 → clear 不写历史；现有历史只追加",
              len(hist) == 1 and hist[0]["state"] == "uncertain", hist)
        r5 = ml.decide(tmp, shas, "adopt", "")
        led = ml.load(tmp)
        check("L4 adopt 覆盖状态且历史追加（乙 2 条）",
              r5.get("changed") == 2 and len(led["entries"][sha_b]["history"]) == 2)
        check("L4 状态 = adopted", led["entries"][sha_b]["state"] == "adopted")

        print("\n[L5] 幂等与 clear")
        again = ml.decide(tmp, [sha_b], "adopt", "")
        check("L5 同状态重复提交 = skipped",
              again.get("changed") == 0 and len(again.get("skipped") or []) == 1, again)
        cl = ml.decide(tmp, [sha_b], "clear", "")
        led = ml.load(tmp)
        check("L5 clear 回到未判且历史保留（3 条）",
              cl.get("changed") == 1 and led["entries"][sha_b]["state"] == "undecided"
              and len(led["entries"][sha_b]["history"]) == 3,
              led["entries"][sha_b].get("history"))
        check("L5 非法 action 被拒", ml.decide(tmp, [sha_b], "drop", "").get("ok") is False)
        check("L5 非法 hash 被拒", ml.decide(tmp, ["不是sha"], "adopt", "").get("ok") is False)

        print("\n[L6] 与列表/回执合表")
        # 甲 = 否决；乙 = undefined。回执里甲 pending、乙 rejected，会点出两条不同的事实。
        rcpt = {
            "ok": True, "reused": False, "generated_at": "2026-12-27T00:00:00",
            "run_id": "r-test", "counts": {"total": 2, "pending": 1, "rejected": 1},
            "items": [
                {"name": "分类/甲.md", "sha256": sha_new, "status": "pending",
                 "in_model": True, "reason": ""},
                {"name": "乙.md", "sha256": sha_b, "status": "rejected",
                 "in_model": False, "reason": "作者已否决：测试"},
            ],
            "output": {
                "available": True,
                "coverage": {sha_new: {"count": 0, "samples": []}},
                "zero_output": [sha_new],
                "zero_output_names": ["分类/甲.md"],
                "rejected_still_referenced": [sha_b],
                "rejected_still_referenced_names": ["乙.md"],
                "untraced_entries": 0,
            },
        }
        ml.write_receipt(tmp, rcpt)
        rows = MaterialsManager(raw).list_materials()["items"]
        ann = ml.annotate_rows(tmp, rows)
        by = {x["name"]: x for x in ann["items"]}
        check("L6 行上有 status/state 两套事实",
              by["分类/甲.md"]["receipt"]["status"] == "pending"
              and by["分类/甲.md"]["state"] == "undecided", by["分类/甲.md"])
        check("L6 零产出标出来", by["分类/甲.md"]["receipt"]["zero_output"] is True,
              by["分类/甲.md"]["receipt"])
        check("L6 被否素材仍被设定引用要能点出（receipt 摘要计数）",
              ann["receipt"]["rejected_still_referenced"] == 1, ann["receipt"])
        check("L6 台账更新时间和清点项在",
              ann["ledger"]["updated_at"] and "undecided" in ann["ledger"]["states"])

        print("\n[L7] 台账损坏：WARN + 写前备份")
        ledp = ml.ledger_path(tmp)
        ledp.write_text("{ 坏 Json", encoding="utf-8")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            led_bad = ml.load(tmp)
        check("L7 损坏 → WARN + _corrupt，不抛",
              "WARN" in buf.getvalue() and led_bad.get("_corrupt"), buf.getvalue()[:100])
        r7 = ml.decide(tmp, [sha_b], "adopt", "恢复")
        backups = list(ledp.parent.glob("materials_ledger.corrupt-*.json"))
        check("L7 写前留下损坏备份，且新表可用",
              bool(backups) and r7.get("changed") == 1 and ml.load(tmp)["entries"][sha_b]["state"] == "adopted",
              [p.name for p in backups])

        print("\n[L8] 覆盖匹配：source 精确/兜底；无 source = untraced")
        from utils.material_ledger import coverage
        setting = {
            "characters": [
                {"name": "甲", "source": "甲.md"},
                {"name": "乙", "source": "《乙》"},
                {"name": "丙", "source": ""},
            ],
            "world": {},
            "plot_fragments": [{"id": "f1", "source": "分类/甲", "summary": "某情节"}],
            "timeline": [],
        }
        items = [
            {"sha256": sha_new, "name": "分类/甲.md", "source": str(moved),
             "normalized": "normalized/分类__甲.md", "status": "pending"},
            {"sha256": sha_b, "name": "乙.md", "source": str(b),
             "normalized": "normalized/乙.md", "status": "pending"},
        ]
        cov, untraced, total = coverage(setting, items)
        check("L8 精确名的角色/情节落到甲",
              cov.get(sha_new, {}).get("count") == 2, cov)
        check("L8 《乙》 按 source 名落到乙",
              cov.get(sha_b, {}).get("count") == 1, cov)
        check("L8 空 source 算 untraced（不是没问题）", untraced == 1 and total == 4,
              (untraced, total))

        print("\n" + "=" * 70)
        print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
        if FAIL:
            print("FAIL:", FAIL)
            return 1
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
