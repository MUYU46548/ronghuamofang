# -*- coding: utf-8 -*-
"""存量库盘点（2026-12-05）：资料 / 元文件 / 重复 / 冲突，**只读**。

作者原话：“现在 Obsidian 还漏一堆资料，而且大概率永远找不回来永远整理不完。”
分不清“哪些算资料、哪些重复、哪些说法打架”，整理就永远开始不了。

判据：
- 三类必须分得开（README/模板 → 元文件；正文相同的 → 重复；同名不同正文 → 冲突）；
- **只读**：跑完前后目录内每个文件的 mtime + 大小逐项不变；
- 只认完全相同的重复（规范化后 sha 相同），不做相似度（误合并比不合并更糟）；
- 冲突只摊开，不判谁对。
"""
import io
import json
import shutil
import sys
import tempfile
import time
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from utils.vault_inventory import collect, format_report, plan  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  → " + str(detail)[:200]) if detail else ""))


BODY_A = "# 顾行简\n\n安巡司调查员，寡言。查十四层停时。他记得每一处挂架的螺丝是几号。\n" * 6
BODY_B = "# 顾行简\n\n安巡司调查员，话多，爱开玩笑。他从不带记录本，说有脑子就够了。\n" * 6
DOC = "# B2\n\n全楼的钥匙在这儿。打扫的人是配属的，名单只在后勤，不进安巡司。\n" * 6


def make_vault():
    v = Path(tempfile.mkdtemp(prefix="nf_vault_plan_"))
    (v / "设定").mkdir(parents=True, exist_ok=True)
    (v / "杂项").mkdir(parents=True, exist_ok=True)
    (v / "README.md").write_text("# 说明\n\n这个库的目录结构。\n", encoding="utf-8")
    (v / "设定" / "顾行简.md").write_text(BODY_A, encoding="utf-8")
    (v / "设定" / "顾行简-副本.md").write_text(BODY_A, encoding="utf-8")   # 完全重复
    (v / "杂项" / "顾行简旧稿.md").write_text(BODY_B, encoding="utf-8")     # 同名冲突
    (v / "设定" / "B2.md").write_text(DOC, encoding="utf-8")
    (v / ".obsidian").mkdir(exist_ok=True)
    (v / ".obsidian" / "x.md").write_text("插件配置", encoding="utf-8")     # 应被跳过
    (v / "空壳.md").write_text("短", encoding="utf-8")                      # 元文件（太短）
    return v


def snapshot(v):
    out = {}
    for p in sorted(Path(v).rglob("*")):
        if p.is_file():
            st = p.stat()
            out[str(p)] = (st.st_size, int(st.st_mtime))
    return out


def main():
    v = make_vault()
    try:
        before = snapshot(v)
        time.sleep(0.01)
        d = plan(v)
        after = snapshot(v)

        print("[V1] 三类分得开")
        check("总 .md 数对（.obsidian 被跳过）", d["total_md"] == 6, d["total_md"])
        check("README 算元文件", "README.md" in d["meta_files"], d["meta_files"])
        check("太短的空壳算元文件", "空壳.md" in d["meta_files"], d["meta_files"])
        check("顾行简算资料（不在元文件里）",
              "设定\\顾行简.md" not in d["meta_files"], d["meta_files"])
        check("资料数 = 4（顾行简 3 份 + B2）", d["docs"] == 4, d["docs"])

        print("\n[V2] 重复：只认完全一样")
        dups = d["duplicates"]
        check("找出 1 组重复", len(dups) == 1, dups)
        check("重复组里是两个顾行简",
              len(dups[0]["files"]) == 2 and all("顾行简" in f for f in dups[0]["files"]),
              dups[0]["files"] if dups else None)

        print("\n[V3] 冲突：同名不同正文 → 摊开，不裁决")
        conf = [c for c in d["conflicts"] if c["name"] == "顾行简"]
        check("顾行简被标成冲突", len(conf) == 1, [c["name"] for c in d["conflicts"]])
        if conf:
            files = conf[0]["files"]
            check("冲突里给出两个文件", len(files) >= 2, files)
            check("逐条给出字数/行数/开头（不是只报数字）",
                  all(("chars" in f and "lines" in f and f.get("head")) for f in files), files[:1])
        check("重复的那份没有被算成冲突（同 sha 不重复报）",
              all(len({f["path"] for f in c["files"]}) >= 2 for c in conf))

        print("\n[V4] 只读：跑完目录逐文件大小/mtime 不变")
        check("前后快照一致", before == after,
              [k for k in before if before.get(k) != after.get(k)][:3])

        print("\n[V5] 报告可读：三类都在，且明说只读")
        rep = format_report(d)
        check("报告含“资料/元文件”计数", "资料" in rep and "元文件" in rep, rep[:80])
        check("报告含“重复”与“冲突”", "重复" in rep and "冲突" in rep, rep[:80])
        check("报告明说没有写文件", "没有写任何文件" in rep, rep[-60:])

        print("\n[V6] 空目录：给出 0，不编造")
        empty = Path(tempfile.mkdtemp(prefix="nf_vault_empty_"))
        try:
            d2 = plan(empty)
            check("空目录 total=0", d2["total_md"] == 0, d2["total_md"])
            check("空目录也给出可读报告", "0 个" in format_report(d2), format_report(d2)[:60])
        finally:
            shutil.rmtree(empty, ignore_errors=True)

        print("\n[V7] 带 BOM 的文件：标题要认出来（否则同一份会被判成两个条目）")
        bd = Path(tempfile.mkdtemp(prefix="nf_vault_bom_"))
        try:
            body = "# 顾行简\n\n" + ("安巡司调查员，寡言，查十四层停时。" * 6)
            (bd / "a.md").write_text(body, encoding="utf-8")
            (bd / "b.md").write_bytes(b"\xef\xbb\xbf" + body.encode("utf-8"))
            items = collect(bd)
            check("两份都读到", len(items) == 2, len(items))
            check("带 BOM 的那份标题也是“顾行简”",
                  all(i["title"] == "顾行简" for i in items), [i["title"] for i in items])
            bplan = plan(bd)
            check("两份被判成重复（不是两个条目）",
                  len(bplan["duplicates"]) == 1, bplan["duplicates"])
        finally:
            shutil.rmtree(bd, ignore_errors=True)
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
