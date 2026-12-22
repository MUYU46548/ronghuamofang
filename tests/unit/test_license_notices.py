# -*- coding: utf-8 -*-
"""许可与版权声明自检（2026-12-22）。

钉三件事：
1. THIRD-PARTY.md 记录了 AI_NovelGenerator（AGPL-3.0）只是“研究参考”，
   明说没有复制/搬运代码，也不是依赖；
2. 安装包把 LICENSE 与 THIRD-PARTY.md 一起带走（不能只留在仓库网页里）；
3. 本体仍是 MIT，没有因为参考 AGPL 项目就改许可。

用法：python tests/unit/test_license_notices.py
"""
import io
import json
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = Path(__file__).resolve().parents[2]
PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                          ("  -> " + str(detail)[:220]) if (detail and not cond) else ""))


def main():
    third = (ROOT / "THIRD-PARTY.md").read_text(encoding="utf-8")
    license_text = (ROOT / "LICENSE").read_text(encoding="utf-8")
    pkg = json.loads((ROOT / "console" / "package.json").read_text(encoding="utf-8"))
    extras = pkg.get("build", {}).get("extraResources", [])

    print("\n=== 研究参考声明 ===")
    check("写明 AI_NovelGenerator", "AI_NovelGenerator" in third)
    check("标明 AGPL-3.0", "AGPL-3.0" in third)
    check("明说没有复制/搬运代码", "没有复制" in third and "提示词" in third)
    check("明说不是依赖/不随包分发", "不构成依赖" in third and "没有把它列为" in third)
    check("本体仍是 MIT", "MIT" in third and "MIT License" in license_text)
    check("没有把 AI_NovelGenerator 列进运行期依赖表",
          "| AI_NovelGenerator |" not in third)

    print("\n=== 许可文件随安装包 ===")
    targets = {item.get("to"): item.get("from") for item in extras if isinstance(item, dict)}
    check("extraResources 带 LICENSE", targets.get("LICENSE") == "../LICENSE", targets)
    check("extraResources 带 THIRD-PARTY.md",
          targets.get("THIRD-PARTY.md") == "../THIRD-PARTY.md", targets)

    print("\n" + "=" * 54)
    print("  通过 %d / 失败 %d" % (len(PASS), len(FAIL)))
    for f in FAIL:
        print("    -", f)
    print("=" * 54)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
