# -*- coding: utf-8 -*-
"""发布包卫生：gitignored 的本机配置绝不随安装包发布（2026-12-30）。

用户反馈（log_20261230093818_zpy8xy）：本机模板目录路径是否写死在代码里？这东西要发布。

0.12.0 的实际问题：源码没写死，但 `console/package.json` 把整个 `../config`
塞进 `payload/config`，把作者本机 gitignored 的 `writeback.local.yaml`、
`system.local.yaml`、`project.yaml`、`history/` 一起发进了安装包。
本文件钉住三层：
  1. 打包配置：extraResources 的 config 过滤必须排除本机文件；
  2. 播种逻辑：seedWorkspace 不播种本机文件，缺 project.yaml 时由 example 生成；
  3. 发版核验：payload_config_leaks 能抓出解包后 payload 里混入的本机文件。
"""
import io
import json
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
                           ("  → " + str(detail)[:240]) if detail else ""))


def main():
    import nfctl
    from nfctl import payload_config_leaks

    print("=== 1. 打包配置不得带本机配置 ===")
    pkg = json.loads((ROOT / "console" / "package.json").read_text(encoding="utf-8"))
    extras = (pkg.get("build") or {}).get("extraResources") or []
    cfg_entries = [e for e in extras if e.get("to") == "payload/config"]
    check("extraResources 有 payload/config 条目", len(cfg_entries) == 1, cfg_entries)
    flt = (cfg_entries[0].get("filter") if cfg_entries else []) or []
    flt_text = " ".join(flt)
    for pat in ("!**/*.local.yaml", "!**/project.yaml", "!**/history/**",
                "!**/license_ack.json"):
        check("config 过滤含 %s" % pat, pat in flt_text, flt)

    print("=== 2. 播种逻辑不搬本机配置，缺 project.yaml 用 example 生成 ===")
    main_js = (ROOT / "console" / "main" / "index.js").read_text(encoding="utf-8")
    check("seedSkipConfig 守卫存在", "function seedSkipConfig(" in main_js)
    check("配置播种逐文件调用 seedSkipConfig",
          main_js.count("seedSkipConfig(f)") >= 2,
          main_js.count("seedSkipConfig(f)"))
    check("缺 project.yaml 由 project.yaml.example 生成",
          "由 project.yaml.example 生成 project.yaml 骨架" in main_js)
    check("不再整目录 cpSync 配置", "fs.cpSync(cfgSrc, cfgDst" not in main_js)

    print("=== 3. 解包后 payload 核验能抓本机文件 ===")
    with tempfile.TemporaryDirectory() as td:
        clean = Path(td) / "clean"
        cfg = clean / "config"
        cfg.mkdir(parents=True)
        (cfg / "system.yaml").write_text("engine: dsh\n", encoding="utf-8")
        (cfg / "project.yaml.example").write_text("book: {}\n", encoding="utf-8")
        (cfg / "export.yaml").write_text("a: 1\n", encoding="utf-8")
        check("干净 payload 无命中", payload_config_leaks(clean) == [],
              payload_config_leaks(clean))

        dirty = Path(td) / "dirty"
        cfg = dirty / "config"
        (cfg / "history").mkdir(parents=True)
        (cfg / "system.yaml").write_text("engine: dsh\n", encoding="utf-8")
        (cfg / "project.yaml").write_text("book: {}\n", encoding="utf-8")
        (cfg / "system.local.yaml").write_text("vault_path: x\n", encoding="utf-8")
        (cfg / "writeback.local.yaml").write_text("writeback: {}\n", encoding="utf-8")
        (cfg / "license_ack.json").write_text("{}\n", encoding="utf-8")
        (cfg / "history" / "project_20260101.yaml").write_text("old\n", encoding="utf-8")
        (cfg / "system.yaml.bak").write_text("old\n", encoding="utf-8")
        leaks = payload_config_leaks(dirty)
        for rel in ("config/project.yaml", "config/system.local.yaml",
                    "config/writeback.local.yaml", "config/license_ack.json",
                    "config/history/project_20260101.yaml", "config/system.yaml.bak"):
            check("抓到泄露 %s" % rel, rel in leaks, leaks)
        check("project.yaml.example 不算泄露",
              not any("project.yaml.example" in x for x in leaks), leaks)

    print("=== 4. 源码公开配置不含本机盘符路径 ===")
    import re as _re
    bad = []
    for name in ("system.yaml", "export.yaml", "world_rules.yaml",
                 "obsidian_templates.yaml", "project.yaml.example"):
        p = ROOT / "config" / name
        if not p.is_file():
            bad.append(name + "（缺失）")
            continue
        text = p.read_text(encoding="utf-8", errors="replace")
        if _re.search(r"(?<![A-Za-z0-9_])[A-Za-z]:[\\/]", text) or "/Users/" in text:
            bad.append(name)
    check("公开配置不含本机盘符路径", not bad, "; ".join(bad))

    print("=== 5. 当前 dist 的 payload（存在时）不得有本机配置 ===")
    payload_root = ROOT / "console" / "dist" / "win-unpacked" / "resources" / "payload"
    if payload_root.is_dir():
        leaks = payload_config_leaks(payload_root)
        check("dist payload/config 无本机/私密文件", not leaks, leaks)
    else:
        print("  [SKIP] 当前没有 console/dist 解包目录（未打包）")

    print()
    print("test_release_payload_hygiene: %d passed, %d failed"
          % (len(PASS), len(FAIL)))
    raise SystemExit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
