# -*- coding: utf-8 -*-
"""自定义排除文件夹名：嵌套目录只排除它自己，不扩大成整个顶层目录。

2026-12-19 临时修复的判据（作者要求：读设定库要能忽略特定文件夹、可自定义配置）。

旧行为：`scan_vault_preview` 用“任一子孙目录被排除”给顶层目录打 excluded，
界面再据此把整个顶层目录写进保存参数。用户只想排除 `设定/草稿`，保存一次后
`设定` 整棵子树都从检索面消失（静默扩大排除范围）。

本用例钉住：
1. 自定义文件夹名按**名字**在任意层级生效（`草稿` 出现在两个分支都排除）；
2. 顶层目录只在**它自己**被排除时 excluded=True；子目录被排除只标 partial；
3. 用界面同源的“完整 skip_dirs − 沙盒”回存，不会把顶层目录误写进排除项；
4. kb_index 与 scan_vault 两条收集通道都真的不读被排除的子目录。

用法：python tests/unit/test_vault_custom_skip.py
"""
import io
import os
import sys
import tempfile
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  -> " + str(detail)[:240]) if detail else ""))


def _w(p: Path, text: str):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def _build(tmp: Path):
    _w(tmp / "config" / "system.yaml",
       "engine: self\nobsidian:\n  sandbox_dir: obsidian_sandbox\n"
       "  vault_dirs:\n    characters: 设定/人物\n    concepts: 设定/参考\n"
       "    locations: 资料\n")
    _w(tmp / "config" / "system.local.yaml",
       "obsidian:\n  vault_path: %s\n  skip_dirs: ['草稿']\n"
       % (tmp / "vault").as_posix())
    v = tmp / "vault"
    _w(v / "设定" / "人物" / "岑野.md", "# 岑野\n虚构人物词条，内容足够长用于测试。\n")
    _w(v / "设定" / "参考" / "旧码头.md", "# 旧码头\n虚构地点词条，内容足够长用于测试。\n")
    _w(v / "设定" / "草稿" / "随手.md", "# 随手\n自造草稿，不该进检索。\n")
    _w(v / "资料" / "正典.md", "# 正典\n虚构资料词条，内容足够长用于测试。\n")
    _w(v / "资料" / "草稿" / "另一个.md", "# 另一个\n自造草稿，不该进检索。\n")
    (v / ".obsidian").mkdir(parents=True, exist_ok=True)
    _w(v / ".obsidian" / "app.json", '{"theme": "dark"}')
    _w(v / "obsidian_sandbox" / "候选.md", "# 沙盒产物\n系统自己写回的，不该进检索。\n")
    return v


def _with_root(tmp, fn):
    import nf_api as api
    from utils import config_io, setting_schema
    old_root, old_cwd = api.ROOT, os.getcwd()
    old_cfg_root = getattr(config_io, "ROOT", None)
    api.ROOT = Path(tmp)
    config_io.ROOT = Path(tmp)
    setting_schema.reset_obsidian_config_cache()
    os.chdir(tmp)
    try:
        return fn()
    finally:
        os.chdir(old_cwd)
        api.ROOT = old_root
        config_io.ROOT = old_cfg_root
        setting_schema.reset_obsidian_config_cache()


def main():
    import obsidian_bridge as OB
    from utils import kb_index
    from utils.config_io import load_config_yaml
    from nf_api_domains import project as dom

    class H:
        headers = {}

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        _build(tmp)

        def run():
            print("\n【1】扫描面：只排子目录，不扩大成整个顶层目录")
            prev = OB.scan_vault_preview()
            by_name = {d["name"]: d for d in prev["top_dirs"]}
            check("‘设定’没有被整棵排除", by_name["设定"]["excluded"] is False,
                  by_name["设定"])
            check("‘设定’标出含被排除子目录（草稿）",
                  by_name["设定"]["partial"] is True
                  and by_name["设定"]["nested_skip"] == ["草稿"], by_name["设定"])
            check("‘资料’同样只标 partial", by_name["资料"]["excluded"] is False
                  and by_name["资料"]["nested_skip"] == ["草稿"], by_name["资料"])
            # 总 6 篇 = 3 篇正典 + 2 篇草稿 + 1 篇沙盒产物（沙盒目录恒排除）
            check("文件计数：2 篇草稿与沙盒产物被排除、3 篇进入检索",
                  prev["total"] == 6 and prev["scanned"] == 3, prev)
            check("默认排除项与用户自定义项都在清单回传",
                  "草稿" in prev["user_skip_dirs"]
                  and ".obsidian" in prev["default_skip_dirs"], prev["user_skip_dirs"])

            print("\n【2】界面同源回存：不把顶层目录误写进排除项")
            from utils.setting_schema import get_skip_dirs
            body = {"exclude": [n for n in prev["skip_dirs"]
                                if n != prev.get("sandbox_dir")]}
            code, resp = dom.handle_config_vault_skip_dirs(H(), body)
            check("回存 200", code == 200 and resp.get("ok"), resp)
            sk = get_skip_dirs()
            check("排除项仍是只有用户写的‘草稿’",
                  "草稿" in sk and "设定" not in sk and "资料" not in sk, sorted(sk))
            local = load_config_yaml(tmp / "config" / "system.local.yaml", default={})
            idle_skip = sorted((local.get("obsidian") or {}).get("skip_dirs") or [])
            check("local 里没被写成 ['设定','资料']", idle_skip == ["草稿"], idle_skip)

            print("\n【3】两条检索通道都真的不读被排除的子目录")
            idx = kb_index.build_index(tmp / "vault", persist=False)
            idx_names = sorted(e.get("name") for e in idx["entries"].values())
            check("倒排索引不含两篇草稿", "随手" not in idx_names and "另一个" not in idx_names,
                  idx_names)
            check("倒排索引保留三段正典", idx["total_files"] == 3, idx["total_files"])
            scan = OB.scan_vault()
            paths = [e.get("path", "") for e in
                     scan["characters"] + scan["world"]]
            check("scan_vault 的条目路径里没有草稿目录",
                  all("草稿" not in p for p in paths), paths)

        _with_root(tmp, run)

    print("\n" + "=" * 60)
    print("自定义排除文件夹：%d 通过 / %d 失败" % (len(PASS), len(FAIL)))
    if FAIL:
        print("失败项: " + ", ".join(FAIL))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
