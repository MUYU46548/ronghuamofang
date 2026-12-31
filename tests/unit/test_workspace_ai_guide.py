# -*- coding: utf-8 -*-
"""工作区 AI 说明种子自检（卡 0132 / 0130 下一步 1，2026-12-31）。

钉三件：
1. `prompts/workspace_ai.md` 存在、短（≤ 5000 字节，避免每次 DSH 输入都被大说明撑爆）、
   无 `{{...}}` 模板占位符、无本机绝对路径；
2. 说明讲清入口与边界：nfctl / `/state` / 审批只归作者 / 不手改 `data/state`；
3. `seedWorkspace()` 只在该工作区根 `AGENTS.md` 缺失时复制它（不覆盖用户已有文件），
   复制后记入 `seededRels`（出厂清单）。

用法：python tests/unit/test_workspace_ai_guide.py
"""
import io
import re
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = Path(__file__).resolve().parents[2]
GUIDE = ROOT / "prompts" / "workspace_ai.md"
MAIN = ROOT / "console" / "main" / "index.js"
PASS, FAIL = [], []

# 与 test_config_and_models 同口径：盘符路径或 POSIX 家目录
ABS_RE = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]:[\\/](?![/\\])|/(?:Users|home)/[^/\s]+/")


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  -> " + str(detail)[:220]) if (detail and not cond) else ""))


def main():
    print("=== 1. 说明文件本身 ===")
    ok = GUIDE.is_file()
    check("prompts/workspace_ai.md 存在", ok, str(GUIDE))
    guide = GUIDE.read_text(encoding="utf-8") if ok else ""
    check("短：≤ 5000 字节（别把开发手册搬进 AI 上下文）",
          0 < len(guide.encode("utf-8")) <= 5000, "%d 字节" % len(guide.encode("utf-8")))
    check("无 {{...}} 占位符（不是模板）", "{{" not in guide and "}}" not in guide)
    check("无本机绝对路径", not ABS_RE.search(guide), ABS_RE.search(guide).group(0)
          if ABS_RE.search(guide) else "")
    for token, label in (
        ("nfctl.py", "nfctl 入口"),
        ("/state", "读 /state 的状态字段"),
        ("config/project.yaml", "先看项目配置"),
        ("审批", "审批边界"),
        ("data/state", "不手改进度文件"),
    ):
        check("说明含 " + label, token in guide)
    check("说明写明审批/采用/改闸门只归作者",
          ("只归作者" in guide or "只能由作者" in guide) and "代替作者签字" in guide)

    print("\n=== 2. 播种逻辑只看缺失、不覆盖 ===")
    src = MAIN.read_text(encoding="utf-8") if MAIN.is_file() else ""
    i = src.find("function seedWorkspace()")
    j = src.find("\nlet BASE", i + 1) if i >= 0 else -1
    body = src[i:j] if i >= 0 and j > i else ""
    check("能抽取 seedWorkspace 函数体", bool(body), "func@%d end@%d" % (i, j))
    check("引用 workspace_ai.md 源文件", "workspace_ai.md" in body)
    check("目标是工作区根 AGENTS.md", 'path.join(ws, "AGENTS.md")' in body
          or "path.join(ws, 'AGENTS.md')" in body)
    check("仅当目标不存在时才复制", "!fs.existsSync(wsAgents)" in body)
    check("复制后记进 seededRels（出厂清单）", 'seededRels.push("AGENTS.md")' in body)
    check("不放进 force 刷新名单（不覆盖用户改过的 AGENTS.md）",
          "AGENTS.md" not in (re.search(r"SEED_FORCE_REFRESH_FILES\s*=\s*\[(.*?)\]", src, re.S)
                              or [""])[0] if re.search(r"SEED_FORCE_REFRESH_FILES\s*=\s*\[(.*?)\]", src, re.S)
          else True)

    print("\n" + "=" * 60)
    print("合计: %d 通过 / %d 失败" % (len(PASS), len(FAIL)))
    if FAIL:
        print("失败项: " + "、".join(FAIL))
    print("=" * 60)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
