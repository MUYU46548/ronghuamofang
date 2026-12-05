# -*- coding: utf-8 -*-
"""候选审核台账（2026-12-05）。

判据：
- 同一批重复导出**不新增行**（幂等），只刷新文件与时间；
- 状态只三态，非法状态拒绝；改状态留时间戳；
- 台账跟目录同生共死（目录里没有就是空台账，不编造）；
- dry_run 不落盘；
- 同名多条时拒绝瞎改（要求用来源路径精确定位）。
"""
import io
import json
import shutil
import sys
import tempfile
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from utils.vault_review import (MANIFEST_NAME, load, manifest_path,  # noqa: E402
                                merge_batch, set_status, set_status_many, summary)

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  → " + str(detail)[:200]) if detail else ""))


ROWS = [
    {"cat": "角色", "name": "顾行简", "source": "角色/顾行简.md", "file": "批次-01/候选·角色·顾行简.md"},
    {"cat": "地点", "name": "B2", "source": "地点/B2.md", "file": "批次-01/候选·地点·B2.md"},
]


def main():
    d = Path(tempfile.mkdtemp(prefix="nf_review_"))
    try:
        print("[R1] 空目录 = 空台账（不编造）")
        s0 = summary(target_dir=d)
        check("空台账 0 条", s0["total"] == 0, s0["total"])
        check("没有台账文件也读得出（不报错）", load(d)["items"] == [], load(d))

        print("\n[R2] 并批：新增 + 幂等")
        r1 = merge_batch(d, "批次-01", ROWS, dry_run=False)
        check("第一次并入 2 条", r1["added"] == 2 and r1["refreshed"] == 0, r1)
        check("台账文件已生成", manifest_path(d).is_file(), str(manifest_path(d)))
        r2 = merge_batch(d, "批次-01", ROWS, dry_run=False)
        check("重复并入不新增（幂等）", r2["added"] == 0 and r2["refreshed"] == 2, r2)
        check("总数仍是 2", summary(target_dir=d)["total"] == 2, summary(target_dir=d)["total"])

        print("\n[R3] 状态：三态 + 时间戳")
        ok = set_status(d, "顾行简", "已通过")
        check("改成已通过成功", ok.get("ok") is True, ok)
        check("带时间戳", bool((ok.get("item") or {}).get("at")), ok.get("item"))
        s = summary(target_dir=d)
        check("统计里 已通过 1 / 待审 1",
              s["by_status"]["已通过"] == 1 and s["by_status"]["待审"] == 1, s["by_status"])
        bad = set_status(d, "顾行简", "随便写着玩")
        check("非法状态被拒", bad.get("ok") is False and "只认" in bad.get("error", ""), bad)
        miss = set_status(d, "不存在的人", "已通过")
        check("不存在的条目被拒", miss.get("ok") is False, miss)

        print("\n[R4] 同名不同类：拒绝瞎改，要求精确定位")
        # 台账按 (分类, 名称) 去重，所以“同名”只会在**不同分类**下并存
        # （同一个人名既是角色又被写成地点条目）。
        merge_batch(d, "批次-02", [{"cat": "地点", "name": "顾行简",
                                    "source": "杂项/顾行简旧稿.md",
                                    "file": "批次-02/x.md"}], dry_run=False)
        amb = set_status(d, "顾行简", "已驳回")
        check("命中多条时拒绝（要求精确定位）",
              amb.get("ok") is False and "精确定位" in amb.get("error", ""), amb)
        exact = set_status(d, "杂项/顾行简旧稿.md", "已驳回")
        check("用来源路径能精确改", exact.get("ok") is True, exact)

        print("\n[R4b] 整批裁决（问卷 Q3=B）：只动待审的，二次确认在界面，这里只管范围")
        d3 = Path(tempfile.mkdtemp(prefix="nf_review_batch_"))
        try:
            rows = [
                {"cat": "角色", "name": "甲", "source": "a.md", "file": "a.md", "id": "id_a"},
                {"cat": "角色", "name": "乙", "source": "b.md", "file": "b.md", "id": "id_b"},
                {"cat": "角色", "name": "丙", "source": "c.md", "file": "c.md", "id": "id_c"},
            ]
            merge_batch(d3, "批次-01", rows, dry_run=False)
            set_status(d3, "a.md", "已驳回")
            r = set_status_many(d3, ["a.md", "b.md", "c.md"], "已通过")
            check("改了 2 条、跳过 1 条已裁决", (r["changed"], r["skipped"]) == (2, 1), r)
            s = summary(target_dir=d3)
            check("已驳回的没被翻案", s["by_status"]["已驳回"] == 1, s["by_status"])
            check("待审清零", s["by_status"]["待审"] == 0, s["by_status"])
            bad = set_status_many(d3, ["a.md"], "瞎写")
            check("非法状态被拒", bad.get("ok") is False, bad)
        finally:
            shutil.rmtree(d3, ignore_errors=True)

        print("\n[R5] dry_run 不落盘")
        d2 = Path(tempfile.mkdtemp(prefix="nf_review_dry_"))
        try:
            r = merge_batch(d2, "批次-01", ROWS, dry_run=True)
            check("dry_run 报 2 条", r["added"] == 2, r)
            check("dry_run 没写台账", not manifest_path(d2).exists(), str(manifest_path(d2)))
        finally:
            shutil.rmtree(d2, ignore_errors=True)

        print("\n[R6] 台账可回读（JSON 结构稳定）")
        data = json.loads(manifest_path(d).read_text(encoding="utf-8"))
        check("有 items 与 batches", "items" in data and "batches" in data, list(data.keys()))
        check("每行有 status", all("status" in i for i in data["items"]), data["items"][:1])
        check("台账名固定", MANIFEST_NAME == "候选清单.json", MANIFEST_NAME)
    finally:
        shutil.rmtree(d, ignore_errors=True)

    print("\n" + "=" * 66)
    print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    if FAIL:
        for f in FAIL:
            print("  FAIL:", f)
        sys.exit(1)
    print("全部通过")


if __name__ == "__main__":
    main()
