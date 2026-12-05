# -*- coding: utf-8 -*-
"""设定导出（2026-12-05）：书 → 词条，两种模式。

## 要解决什么（作者原话）

> “小说写完后设定如何回写（不回写日后必忘，现在 Obsidian 还漏一堆资料，
>   而且大概率永远找不回来永远整理不完）。”

## 判据（本用例锁死的四条）

1. **A 模式必须配库**：没配 `obsidian.vault` 就报错，**不许猜路径**（猜错=往别人库里乱写）；
2. **沙盒必须在库内**：默认 `<vault>/rhmf-sandbox`；配到库外一律拒绝；
3. **只写沙盒**：跑完 A 模式，库根下除沙盒外零新增文件；
4. **dry-run 零落盘**、**重跑幂等**（同名词条覆盖，不产生第二份）。

用法：python tests/unit/test_setting_export.py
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

from utils.setting_export import (entries_from_setting, export_setting,  # noqa: E402
                                  resolve_target)

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  → " + str(detail)[:200]) if detail else ""))


SETTING = {
    "characters": [{"name": "顾行简", "role": "安巡司调查员",
                    "motive": "查清十四层停时", "tone": "寡言", "flaw": "不信人"}],
    "world": {"locations": {"B2": {"desc": "全楼的钥匙在这儿"}},
              "factions": {"安巡司": {"desc": "负责楼内安全"}},
              "magic_system": {}, "items": {"门禁卡": {"desc": "认卡不认人"}}},
    "plot_fragments": [{"title": "停时", "text": "两次都停在行程前一晚"}],
    "timeline": [{"when": "06-24 02:38", "what": "十四层停时"}],
}


def make_ws(vault=None, sandbox=None, mode="obsidian", out_dir=""):
    ws = Path(tempfile.mkdtemp(prefix="nf_export_"))
    (ws / "config").mkdir(parents=True, exist_ok=True)
    (ws / "data" / "setting").mkdir(parents=True, exist_ok=True)
    (ws / "data" / "setting" / "setting.json").write_text(
        json.dumps(SETTING, ensure_ascii=False), encoding="utf-8")
    (ws / "config" / "project.yaml").write_text(
        'book:\n  name: "雾港核心"\n  chapters: 3\n', encoding="utf-8")
    cfg = ["setting_export:", "  mode: %s" % mode,
           "  obsidian:", "    vault: %s" % (json.dumps(vault) if vault else '""'),
           "    sandbox: %s" % (json.dumps(sandbox) if sandbox else '""'),
           "  markdown:", "    out_dir: %s" % (json.dumps(out_dir) if out_dir else '""')]
    (ws / "config" / "export.yaml").write_text("\n".join(cfg) + "\n", encoding="utf-8")
    return ws


def main():
    print("[E1] 设定摊成词条")
    ents = entries_from_setting(SETTING)
    cats = {}
    for e in ents:
        cats[e["cat"]] = cats.get(e["cat"], 0) + 1
    check("角色 1 条", cats.get("角色") == 1, cats)
    check("地点 1 条", cats.get("地点") == 1, cats)
    check("势力 1 条", cats.get("势力") == 1, cats)
    check("物品 1 条", cats.get("物品") == 1, cats)
    check("情节碎片 1 条", cats.get("情节碎片") == 1, cats)
    check("时间线 1 条", cats.get("时间线") == 1, cats)

    print("\n[E2] A 模式：没配库 → 拒绝，不许猜路径")
    ws = make_ws(vault=None)
    try:
        t = resolve_target(ws)
        check("没配库时 ok=False", t["ok"] is False, t)
        check("说清是“没配 Obsidian 库路径”", "没配" in t["error"], t["error"])
        d = export_setting(ws, dry_run=True)
        check("导出直接不开始（不落任何文件）", d.get("count", 0) == 0 and not d["written"],
              d.get("written"))
    finally:
        shutil.rmtree(ws, ignore_errors=True)

    print("\n[E3] A 模式：配了库 → 沙盒默认 <vault>/rhmf-sandbox，只写沙盒")
    vault = Path(tempfile.mkdtemp(prefix="nf_vault_"))
    ws = make_ws(vault=str(vault))
    try:
        t = resolve_target(ws)
        check("沙盒路径 = <vault>/rhmf-sandbox",
              Path(t["dir"]) == (vault / "rhmf-sandbox").resolve(), t["dir"])
        before = {p.name for p in vault.iterdir()}
        d = export_setting(ws, dry_run=True)
        check("dry-run 报出 6 个词条", d["count"] == 6, d["count"])
        check("dry-run 盘上零新增", {p.name for p in vault.iterdir()} == before,
              [p.name for p in vault.iterdir()])
        d2 = export_setting(ws, dry_run=False)
        sb = vault / "rhmf-sandbox"
        files = sorted(p.name for p in sb.glob("*.md"))
        check("真写落到沙盒里", len(files) == 6, files)
        check("文件名带分类前缀", any(f.startswith("角色·") for f in files), files)
        top = {p.name for p in vault.iterdir()}
        check("库根下除沙盒外零新增（库本体不动）", top == before | {"rhmf-sandbox"}, top)
        role = next(sb.glob("角色·*.md")).read_text(encoding="utf-8")
        check("词条带 Obsidian frontmatter（tags/source）",
              "tags:" in role and "source:" in role, role[:60])
        check("词条带书名来源", "雾港核心" in role, role[:80])
        d3 = export_setting(ws, dry_run=False)
        check("重跑幂等（还是 6 个，不翻倍）", len(list(sb.glob("*.md"))) == 6,
              len(list(sb.glob("*.md"))))
        check("覆盖前留了 .bak", bool(list(sb.glob("*.md.bak"))), "")
    finally:
        shutil.rmtree(ws, ignore_errors=True)
        shutil.rmtree(vault, ignore_errors=True)

    print("\n[E4] A 模式：沙盒配到库外 → 拒绝（库外不是沙盒）")
    vault = Path(tempfile.mkdtemp(prefix="nf_vault_"))
    outside = Path(tempfile.mkdtemp(prefix="nf_outside_"))
    ws = make_ws(vault=str(vault), sandbox=str(outside / "sb"))
    try:
        t = resolve_target(ws)
        check("库外沙盒被拒", t["ok"] is False, t)
        check("说清“必须在库内”", "必须在库内" in t["error"], t["error"])
        d = export_setting(ws, dry_run=False)
        check("被拒时一个文件都不写", not list(outside.rglob("*.md")), "")
    finally:
        shutil.rmtree(ws, ignore_errors=True)
        shutil.rmtree(vault, ignore_errors=True)
        shutil.rmtree(outside, ignore_errors=True)

    print("\n[E5] B 模式：默认 exports/setting，纯 Markdown，与 data/ 分开")
    ws = make_ws(mode="markdown")
    try:
        t = resolve_target(ws)
        check("默认目录 = <root>/exports/setting",
              Path(t["dir"]) == (ws / "exports" / "setting").resolve(), t["dir"])
        check("不在 data/ 底下（换书清书不会带走）", "data" not in str(t["dir"]),
              t["dir"])
        d = export_setting(ws, dry_run=False)
        check("写了 6 个文件", len(list((ws / "exports" / "setting").glob("*.md"))) == 6,
              d["count"])
        one = next((ws / "exports" / "setting").glob("*.md")).read_text(encoding="utf-8")
        check("兼容模式 frontmatter 用 title/category（不硬塞 Obsidian 标签）",
              "title:" in one and "category:" in one and "tags:" not in one, one[:60])
    finally:
        shutil.rmtree(ws, ignore_errors=True)

    print("\n[E6] 自定义路径优先于默认（两个都归用户定）")
    ws = make_ws(mode="markdown", out_dir=str(Path(tempfile.gettempdir()) / "nf_mydir_x"))
    try:
        t = resolve_target(ws)
        check("自定义输出目录生效", t["dir"].endswith("nf_mydir_x"), t["dir"])
    finally:
        shutil.rmtree(ws, ignore_errors=True)

    print("\n[E6b] 相对 out_dir 必须落在项目根下（不能落在进程 cwd）")
    ws = make_ws(mode="markdown", out_dir="exports/setting")
    try:
        import os as _os
        cwd = _os.getcwd()
        _os.chdir(tempfile.gettempdir())          # 换掉 cwd，模拟后端从别处启动
        try:
            t = resolve_target(ws)
            check("落点是 <root>/exports/setting（不是 cwd 下）",
                  Path(t["dir"]) == (ws / "exports" / "setting").resolve(), t["dir"])
        finally:
            _os.chdir(cwd)
    finally:
        shutil.rmtree(ws, ignore_errors=True)

    print("\n[E7] 没有设定集：说清原因，不假装成功")
    ws = make_ws(mode="markdown")
    try:
        (ws / "data" / "setting" / "setting.json").unlink()
        d = export_setting(ws, dry_run=True)
        check("报错写清“还没有设定集”", "还没有设定集" in str(d.get("error")), d.get("error"))
        check("count 为 0 而不是编一个数", d.get("count", 0) == 0, d.get("count"))
    finally:
        shutil.rmtree(ws, ignore_errors=True)

    print("\n" + "=" * 66)
    print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    if FAIL:
        for f in FAIL:
            print("  FAIL:", f)
        sys.exit(1)
    print("全部通过")


if __name__ == "__main__":
    main()
