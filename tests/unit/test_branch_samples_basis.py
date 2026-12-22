# -*- coding: utf-8 -*-
"""分支样例（branch_samples）的依据封条回归（2026-12-22）。

锁住：生成时记章大纲来源；生成后章大纲变化 -> 提交旧样例被拒；
带封条提交的提案在批准前章大纲又变 -> 批准被拒且不写盘；
章大纲恢复后同一提案仍可正常批准。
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

from utils import branch_samples, discuss                  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                          ("  -> " + str(detail)[:200]) if (detail and not cond) else ""))


CHAP = """## 第三章 仙台争花火

- 核心事件：
  1. 主角甲与主角乙争论出征规模
- 涉及角色：主角甲；主角乙
- 功能：转折
- 衔接：承接第二章
"""

GOOD_JSON = json.dumps({"samples": [
    {"label": "克制隐忍", "text": "主角甲没有立刻回答。", "why": "适合慢热铺陈"},
    {"label": "外放热烈", "text": "主角甲一掌拍在桌上。", "why": "适合冲突驱动"},
    {"label": "冷峻疏离", "text": "星图在两人之间发着冷光。", "why": "适合旁观视角"},
]}, ensure_ascii=False)


class FakeClient:
    def _post_chat(self, messages, temperature=None, max_tokens=None):
        return (GOOD_JSON, {"prompt_tokens": 100, "completion_tokens": 100},
                "fake-model", "stop")


def _tmp_root():
    t = Path(tempfile.mkdtemp(prefix="nfs_branch_basis_"))
    d = t / "data" / "outline" / "chapters"
    d.mkdir(parents=True)
    (d / "03.md").write_text(CHAP, encoding="utf-8")
    return t


def main():
    print("== 分支样例依据封条 ==")
    t = _tmp_root()
    try:
        print("\n[1] 生成带依据")
        ok, err, payload = branch_samples.generate_branch_samples(
            3, kind="tone", note="压一压气氛", client=FakeClient(), root=str(t))
        check("生成成功", ok, err)
        basis = (payload or {}).get("basis") or {}
        check("候选带依据封条（记录章大纲来源）",
              basis.get("schema") == 1
              and any(r.get("resource_type") == "outline_chapter"
                      for r in (basis.get("source_refs") or [])),
              basis)
        check("样例有 3 条", len((payload or {}).get("samples") or []) == 3)

        print("\n[2] 章大纲变了 -> 提交旧样例被拒")
        chap = t / "data" / "outline" / "chapters" / "03.md"
        saved = chap.read_text(encoding="utf-8")
        changed = saved.replace("仙台争花火", "仙台争花火（改）")
        chap.write_text(changed, encoding="utf-8")
        ok_bad, err_bad, _ = branch_samples.submit_chosen(
            3, "tone", "克制隐忍", "主角甲没有立刻回答。", why="适合慢热铺陈",
            basis=basis, root=str(t))
        check("提交拒收旧样例",
              (not ok_bad) and "变化" in (err_bad or ""), err_bad)

        print("\n[3] 恢复后提交 → 提案带封条")
        chap.write_text(saved, encoding="utf-8")
        ok_ok, err_ok, rel = branch_samples.submit_chosen(
            3, "tone", "克制隐忍", "主角甲没有立刻回答。", why="适合慢热铺陈",
            basis=basis, root=str(t))
        check("恢复后可提交", ok_ok and bool(rel), err_ok)
        draft = (t / rel).read_text(encoding="utf-8") if rel else ""
        check("提案锚点带依据封条", '"basis"' in draft)

        print("\n[4] 提交后章大纲又变 -> 批准被拒，不写盘")
        chap.write_text(changed, encoding="utf-8")
        ok_apply, msg_apply = discuss.apply_proposal(rel, root=str(t))
        check("批准拒收", (not ok_apply) and "变化" in (msg_apply or ""), msg_apply)
        check("拒收时章大纲没再被改", "仙台争花火（改）" in chap.read_text(encoding="utf-8"))
        check("拒收时没生成备份",
              not list((t / "data" / "outline" / "chapters").glob("03_v*.bak")))

        print("\n[5] 恢复后可批准（封条不误杀正常路径）")
        chap.write_text(saved, encoding="utf-8")
        ok2, msg2 = discuss.apply_proposal(rel, root=str(t))
        check("恢复后批准成功", ok2, msg2)
        check("优化点已写回", "克制隐忍" in chap.read_text(encoding="utf-8")
              or "主角甲没有立刻回答" in chap.read_text(encoding="utf-8"))
    finally:
        shutil.rmtree(t, ignore_errors=True)

    print("\n" + "=" * 60)
    print("  通过 %d / 失败 %d" % (len(PASS), len(FAIL)))
    for f in FAIL:
        print("    -", f)
    print("=" * 60)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
