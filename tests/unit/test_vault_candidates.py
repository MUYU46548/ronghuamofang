# -*- coding: utf-8 -*-
"""存量资料 → 候选词条（2026-12-05）。

判据：
- 分类按路径/标题关键词，猜不出归“设定”（不假装聪明）；
- 同名同类只留最长一份，其余记成“另见”，**不合并内容**；
- 每条候选都带 `status: 候选` 与 `source:`（搬进库前一眼看出没审过）；
- 默认 dry-run 零落盘；`--write` 才写，且落地口径复用 setting_export（沙盒/导出目录）；
- A 模式没配库 → 不写、报错，不猜路径。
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

from utils.setting_export import resolve_target  # noqa: E402
from utils.vault_candidates import (build_candidates, classify,  # noqa: E402
                                    render_candidate, write_candidates)

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  → " + str(detail)[:200]) if detail else ""))


LONG = ("这一条写的是某个条目的具体内容，要足够长才算资料而不是元文件。\n"
        "安巡司调查员顾行简，寡言，查十四层停时。他记得每一处挂架的螺丝是几号。\n" * 4)


def make_vault():
    v = Path(tempfile.mkdtemp(prefix="nf_vault_cand_"))
    for sub in ("角色", "地点", "杂项"):
        (v / sub).mkdir(parents=True, exist_ok=True)
    (v / "README.md").write_text("# 说明\n\n目录结构。\n", encoding="utf-8")
    (v / "角色" / "顾行简.md").write_text("# 顾行简\n\n" + LONG, encoding="utf-8")
    (v / "角色" / "顾行简-旧.md").write_text("# 顾行简\n\n" + LONG[:150], encoding="utf-8")
    (v / "地点" / "B2.md").write_text("# B2\n\n" + LONG, encoding="utf-8")
    (v / "杂项" / "随手记.md").write_text("# 随手记\n\n" + LONG, encoding="utf-8")
    return v


def main():
    v = make_vault()
    try:
        print("[C1] 分类按路径/标题关键词")
        check("角色目录 → 角色", classify("角色\\顾行简.md", "顾行简", "") == "角色")
        check("地点目录 → 地点", classify("地点\\B2.md", "B2", "") == "地点")
        check("猜不出 → 设定", classify("杂项\\随手记.md", "随手记", "随便写") == "设定")

        print("\n[C2] 文件 → 候选（元文件不参与）")
        built = build_candidates(v)
        names = [c["name"] for c in built["candidates"]]
        check("候选 3 条（README 被排除）", len(built["candidates"]) == 3, names)
        check("README 没变成候选", "说明" not in names, names)
        cats = {c["name"]: c["cat"] for c in built["candidates"]}
        check("顾行简 → 角色", cats.get("顾行简") == "角色", cats)
        check("B2 → 地点", cats.get("B2") == "地点", cats)

        print("\n[C3] 同名同类：留最长，其余记“另见”，不合并内容")
        gu = [c for c in built["candidates"] if c["name"] == "顾行简"][0]
        check("顾行简只剩一条", len([c for c in built["candidates"] if c["name"] == "顾行简"]) == 1)
        check("留下的是更长的那份", gu["chars"] >= 60, gu["chars"])
        check("另一份进了“另见”", len(gu["also"]) == 1, gu["also"])
        check("另见保留来源路径", "顾行简-旧.md" in gu["also"][0]["source"], gu["also"])

        print("\n[C4] 候选文案：必须能看出“没审过”")
        md = render_candidate(gu, book="雾港核心")
        check("带 status: 候选", "status: 候选" in md, md[:80])
        check("带来源路径", "顾行简" in md and "source:" in md, md[:80])
        check("带“分类可能不准”的提醒", "可能不准" in md, md[-120:])

        print("\n[C5] 默认只列不写；--write 才落地（B 模式）")
        out = Path(tempfile.mkdtemp(prefix="nf_cand_out_"))
        try:
            tgt = {"ok": True, "mode": "markdown", "dir": str(out), "error": ""}
            r1 = write_candidates(v, tgt, dry_run=True)
            check("dry-run 列出 3 个", len(r1["written"]) == 3, len(r1["written"]))
            check("dry-run 盘上零文件", not list(out.glob("*.md")), list(out.glob("*.md")))
            r2 = write_candidates(v, tgt, dry_run=False)
            files = sorted(p.name for p in out.glob("*.md"))
            check("真写 3 个", len(files) == 3, files)
            check("文件名带“候选·”前缀", all(f.startswith("候选·") for f in files), files)
        finally:
            shutil.rmtree(out, ignore_errors=True)

        print("\n[C6] A 模式没配库：不许猜路径，也不许写")
        tgt_bad = resolve_target(v, mode="obsidian")
        check("没配库 → target 不 ok", tgt_bad["ok"] is False, tgt_bad)
        r3 = write_candidates(v, tgt_bad, dry_run=False)
        check("没配库时不写任何文件", not r3["written"], r3["written"])
        check("并说清原因", "没配" in str(r3.get("error")), r3.get("error"))

        print("\n[C7] 空目录：0 条，不编造")
        empty = Path(tempfile.mkdtemp(prefix="nf_cand_empty_"))
        try:
            b2 = build_candidates(empty)
            check("空目录 0 条", len(b2["candidates"]) == 0, b2["candidates"])
        finally:
            shutil.rmtree(empty, ignore_errors=True)

        print("\n[C8] 稳定 id（抄 obsidian-importer 的 Source ID）：改名/搬目录也认得出")
        from utils.vault_candidates import stable_id
        check("同来源 id 相同", stable_id("角色/顾行简.md") == stable_id("角色/顾行简.md"))
        check("不同来源 id 不同", stable_id("a.md") != stable_id("b.md"))
        check("候选带 id", all(c.get("id") for c in built["candidates"]),
              [c.get("id") for c in built["candidates"]])
        md = render_candidate(gu, book="雾港核心")
        check("frontmatter 带 rhmf_id", "rhmf_id:" in md, md[:120])

        print("\n[C9] 你改过的那份，不覆盖（抄 obsidian-importer：update 不覆盖本地更新）")
        out2 = Path(tempfile.mkdtemp(prefix="nf_cand_edit_"))
        try:
            tgt2 = {"ok": True, "mode": "markdown", "dir": str(out2), "error": ""}
            write_candidates(v, tgt2, dry_run=False, batch_size=10)
            target_file = next(out2.rglob("候选·角色·顾行简.md"))
            target_file.write_text(target_file.read_text(encoding="utf-8") + "\n我加的批注\n",
                                   encoding="utf-8")
            r = write_candidates(v, tgt2, dry_run=False, batch_size=10)
            check("被跳过并说清原因",
                  any("改过" in x.get("why", "") for x in (r.get("skipped") or [])),
                  r.get("skipped"))
            check("文件里仍保留你的批注", "我加的批注" in target_file.read_text(encoding="utf-8"))
        finally:
            shutil.rmtree(out2, ignore_errors=True)

        print("\n[C10] 模型分类（问卷 Q2=B）：标明“模型判的”，失败不悄悄退回关键词")
        def fake_model(items):
            return {i["source"]: "地点" for i in items}
        b3 = build_candidates(v, classify_model=fake_model)
        check("模型分类生效", all(c["cat"] == "地点" for c in b3["candidates"]),
              [c["cat"] for c in b3["candidates"]])
        check("标明 classified_by=model",
              all(c.get("classified_by") == "model" for c in b3["candidates"]))
        check("保留关键词判的原值（可回溯）",
              any(c.get("keyword_cat") for c in b3["candidates"]),
              [c.get("keyword_cat") for c in b3["candidates"]])
        mdm = render_candidate(b3["candidates"][0])
        check("候选文案里写明“模型判的”", "模型判的" in mdm, mdm[:160])

        def boom(items):
            raise RuntimeError("模型挂了")
        b4 = build_candidates(v, classify_model=boom)
        check("模型失败时整次中止（不退回关键词）",
              b4.get("candidates") == [] and "模型分类失败" in str(b4.get("error")), b4.get("error"))
    finally:
        shutil.rmtree(v, ignore_errors=True)

    print("\n" + "=" * 66)
    print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    if FAIL:
        for f in FAIL:
            print("  FAIL:", f)
        sys.exit(1)
    print("全部通过")


if __name__ == "__main__":
    main()
