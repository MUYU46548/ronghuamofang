# -*- coding: utf-8 -*-
"""作者已裁决的说法 → 下一轮素材归并的提示词（P1，2026-12-27）。

钉三件事：
| 编号 | 判据 |
|---|---|
| D1 | 素材裁决面板拍过的板会进 `status_context_section()` |
| D2 | “采用某值 / 都不采用 / 保持现状”三种意思都写清楚，且带理由 |
| D3 | 没有裁决时返回空串（不往提示词塞空标题） |
"""
import io
import shutil
import sys
import tempfile
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  → " + str(detail)[:240]) if detail else ""))


def main():
    from utils import manual_conflicts as mc
    from utils import material_state as ms

    tmp = Path(tempfile.mkdtemp(prefix="nf_authdec_"))
    try:
        setting = tmp / "data" / "setting"
        setting.mkdir(parents=True)
        mc.save(tmp, {"conflicts": [
            {"id": "c1", "name": "阿甲", "field": "年龄",
             "values": [{"value": "30", "file": "角色/阿甲.md"},
                        {"value": "32", "file": "角色/阿甲2.md"}]},
            {"id": "c2", "name": "阿乙", "field": "能力",
             "values": [{"value": "控火", "file": "角色/阿乙.md"},
                        {"value": "控水", "file": "角色/阿乙2.md"}]},
            {"id": "c3", "name": "阿丙", "field": "住处",
             "values": [{"value": "渡口", "file": "角色/阿丙.md"}]},
        ]})
        check("D0 裁决账本可写", mc.resolve(tmp, "c1", "30", "作者确认")[0])
        check("D0 都不采用可写", mc.resolve(tmp, "c2", mc.REJECT, "两种说法都不对")[0])
        check("D0 保持现状可写", mc.resolve(tmp, "c3", mc.KEEP, "先不改")[0])

        ctx = ms.status_context_section(
            tombstone_path=str(setting / "tombstones.json"),
            audit_path=str(setting / "merge_audit.json"),
            manual_root=str(tmp))
        check("D1 作者裁决进入状态小节", "作者已裁决的说法" in ctx, ctx[:120])
        check("D2 采用某值写明采用", "采用“30”" in ctx and "年龄" in ctx, ctx[:300])
        check("D2 都不采用不冒充采用", "都不采用" in ctx and "控火" in ctx, ctx[:400])
        check("D2 保持现状写明保持", "保持设定集现状" in ctx, ctx[:500])
        check("D2 理由随裁决进提示词",
              "作者确认" in ctx and "两种说法都不对" in ctx and "先不改" in ctx)

        empty = tmp / "empty"
        (empty / "data" / "setting").mkdir(parents=True)
        blank = ms.status_context_section(
            tombstone_path=str(empty / "data" / "setting" / "tombstones.json"),
            audit_path=str(empty / "data" / "setting" / "merge_audit.json"),
            manual_root=str(empty))
        check("D3 没有裁决时为空串（不塞空标题）", blank == "", repr(blank))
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
