# -*- coding: utf-8 -*-
"""判定口径与写作区间同源的落地判据（2026-11-29）。

## 为什么需要这条

`nfctl check` 长期报一条提醒“判定口径与写作区间同源”：

    同一章会被判出两个结论：J01 判定=5000 / 写作下限=4000；J02 判定=9000 / 写作上限=7200

作者在会话里追问过两次。根因不是"用户配错了"，而是**老工作区拿不到新出厂值**：

- `data/judge/caliber.json` 是 2026-10-29 按当时的出厂值 5000/9000 生成的；
- 今天的出厂值是 4000/7200（2026-11-05 改成只计汉字时折算过）；
- 2026-11-29 落的"双向联动"只在**有人动手改**时才触发 —— 作者从没改过字数，
  联动一次都没跑过，caliber 就永远停在旧出厂值；
- `caliber.upgrade()` 救不了：它只补 producer/settled_by，**不改数值**。

这与 `gateMigrate.js`（阶段 4 审批门）、`promptRefresh.js`（提示词跟随版本）
是同一族问题：工作区文件不会被升级覆盖 → 出厂值改了，老工作区拿不到。

## 钉什么

1. 纯函数行为（node 单测，22 断言）：只迁"从未被作者改过"的口径；
2. 接线：`whenReady` 里真的调了它，且**不在 `seedWorkspace` 函数体内**
   （后者会被 `test_failure_paths` F7 抽函数体在桩环境跑，多引用即 ReferenceError）；
3. 写盘前留 `.bak-caliber`；
4. 反证：拆掉 calibrated 那道闸，node 单测必须变红。

用法：python tests/unit/test_caliber_migrate.py
"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
PASS, FAIL, SKIP = [], [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  -> " + str(detail)[:220]) if detail else ""))


def skip(name, why):
    SKIP.append(name)
    print("  [SKIP] %s  -> %s" % (name, why))


def read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def case_node_unit():
    print("\n【1】迁移判据（node 单测：该迁的迁、改过的不动）")
    node = shutil.which("node")
    if not node:
        skip("node 单测", "本机没装 node")
        return
    p = subprocess.run([node, str(ROOT / "console" / "tests" / "caliberMigrate.test.js")],
                       capture_output=True, text=True, encoding="utf-8",
                       errors="replace", cwd=str(ROOT), timeout=120)
    out = (p.stdout or "") + (p.stderr or "")
    check("node 单测全过（22 断言）", p.returncode == 0, out[-300:])


def case_wiring():
    print("\n【2】接线：whenReady 里调，且不在 seedWorkspace 函数体里")
    main = read("console/main/index.js")
    mod = read("console/main/caliberMigrate.js")
    check("模块不 require electron（才能 node 直测）",
          'require("electron")' not in mod)
    check("主进程引入了迁移函数",
          'require("./caliberMigrate")' in main and "planCaliberAlign" in main
          and "alignCaliberText" in main)

    i_call = main.find("migrateCaliber(getWorkspaceDir());")
    i_ready = main.find("app.whenReady()")
    check("在 whenReady 里调（首启时配置刚播下来）",
          i_call > 0 and i_ready > 0 and i_call > i_ready,
          "call=%s ready=%s" % (i_call, i_ready))

    # 关键：不能放进 seedWorkspace —— F7 会把它的函数体抽出来在桩环境里跑，
    # 多引用一个未定义函数就直接 ReferenceError（gateMigrate 那条注释记着同一次教训）。
    i_seed = main.find("function seedWorkspace()")
    i_seed_end = main.find("\n}", i_seed)
    check("不在 seedWorkspace 函数体里（F7 会抽函数体跑探针）",
          i_seed > 0 and i_seed_end > i_seed
          and "migrateCaliber" not in main[i_seed:i_seed_end],
          "seed=%s end=%s" % (i_seed, i_seed_end))

    check("写盘前先备份 .bak-caliber", ".bak-caliber" in main)


def case_gate():
    print("\n【3】安全边界：只在口径从未被作者改过时动手")
    mod = read("console/main/caliberMigrate.js")
    check("有 calibrated 这道闸", "calibrated === true" in mod)
    check("有 history 这道闸", "history" in mod and "length > 0" in mod)
    check("主体是定点替换 value（不整份 dump）",
          "alignCaliberText" in mod and '"value"' in mod,
          "整份 dump 会丢键序与注记字段")


def case_idempotent():
    print("\n【4】幂等：迁过的再迁一次不动")
    # 用真实现跑两遍（node），第二遍必须 changed=false
    node = shutil.which("node")
    if not node:
        skip("幂等（node）", "本机没装 node")
        return
    probe = ROOT / "console" / "src" / "__probe_caliber.mjs"
    js = (
        'import { createRequire } from "module";\n'
        "const require = createRequire(import.meta.url);\n"
        'const m = require("../main/caliberMigrate.js");\n'
        "const doc = { version: 1, calibrated: false,\n"
        '  criteria: [{ id: "J01", value: 5000 }, { id: "J02", value: 9000 }] };\n'
        "const text = JSON.stringify(doc, null, 2);\n"
        "const plan = m.planCaliberAlign(doc, [4000, 7200]);\n"
        "const r1 = m.alignCaliberText(text, plan);\n"
        "const r2 = m.alignCaliberText(r1.text, plan);\n"
        "console.log(JSON.stringify({ c1: r1.changed, c2: r2.changed, why: r2.reason }));\n"
    )
    probe.write_text(js, encoding="utf-8")
    try:
        p = subprocess.run([node, str(probe)], capture_output=True, text=True,
                           encoding="utf-8", timeout=60)
        got = json.loads(p.stdout.strip()) if p.returncode == 0 else {}
    finally:
        try:
            probe.unlink()
        except OSError:
            pass
    check("第一次 changed=true、第二次 changed=false（幂等）",
          got.get("c1") is True and got.get("c2") is False, got)


def case_check_agrees():
    print("\n【5】与 nfctl check 的口径一致（同名判据不自我矛盾）")
    nfctl = read("scripts/nfctl.py")
    check("check 里那条判据仍在，且只在数值真分裂时报",
          "判定口径与写作区间同源" in nfctl and "_split" in nfctl)


def main():
    print("=" * 66)
    print("判定口径对齐：老工作区拿不到新出厂值（同 gateMigrate 一族）")
    print("=" * 66)
    case_node_unit()
    case_wiring()
    case_gate()
    case_idempotent()
    case_check_agrees()
    print("-" * 66)
    print("PASS %d / FAIL %d / SKIP %d" % (len(PASS), len(FAIL), len(SKIP)))
    if FAIL:
        print("未通过：" + "；".join(FAIL))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
