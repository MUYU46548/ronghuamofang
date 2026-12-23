# -*- coding: utf-8 -*-
"""外部应用落点探测单测（2026-12-23 · 卡 9997f63c）。

钉住：DSH 安装目录/CLI/app.asar 的候选只从环境根动态拼，不写死盘符；
找不到就返回空候选（由调用方如实说“未检测到”）。
运行：python tests/unit/test_app_probe.py
"""
import io
import shutil
import sys
import tempfile
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from utils import app_probe  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  → " + str(detail)[:200]) if detail else ""))


def main():
    base = {
        "USERPROFILE": "D:/Users/tester",
        "LOCALAPPDATA": "D:/Users/tester/AppData/Local",
        "APPDATA": "D:/Users/tester/AppData/Roaming",
        "ProgramFiles": "D:/Program Files",
        "ProgramFiles(x86)": "D:/Program Files (x86)",
        "PATH": "",
    }
    roots = app_probe.env_roots(base)
    check("env_roots 只从环境变量取根",
          roots["localappdata"] == base["LOCALAPPDATA"]
          and roots["program_files"] == base["ProgramFiles"]
          and roots["program_files_x86"] == base["ProgramFiles(x86)"],
          roots)

    # ① 四个环境根都进候选（不假定只装在 LOCALAPPDATA）
    dirs = [str(p).replace("\\", "/") for p in app_probe.dsh_install_dirs(base)]
    check("DSH 安装目录候选含 LOCALAPPDATA/ProgramFiles/ProgramFiles(x86)/APPDATA",
          any("/AppData/Local/Programs/DeepSeek Harness" in d for d in dirs)
          and any("/Program Files/DeepSeek Harness" in d for d in dirs)
          and any("/Program Files (x86)/DeepSeek Harness" in d for d in dirs)
          and any("/AppData/Roaming/Programs/DeepSeek Harness" in d for d in dirs),
          dirs)

    # ② 没有 LOCALAPPDATA 时也不崩，仍从 ProgramFiles 拼
    only_pf = {"ProgramFiles": "D:/Apps"}
    cli = [str(p).replace("\\", "/") for p in app_probe.dsh_cli_candidates(only_pf)]
    check("LOCALAPPDATA 缺失时仍从 ProgramFiles 探测 CLI",
          cli == ["D:/Apps/DeepSeek Harness/resources/runtime/cli/bin/dsh.cmd"], cli)

    # ③ 显式环境变量覆盖优先
    over = dict(base, NF_DSH_INSTALL="E:/custom-dsh")
    dirs2 = [str(p).replace("\\", "/") for p in app_probe.dsh_install_dirs(over)]
    check("NF_DSH_INSTALL 覆盖排第一", dirs2 and dirs2[0] == "E:/custom-dsh", dirs2[:2])

    # ④ PATH 里 dsh 命中 → 反推安装根得到 app.asar 候选
    tmp = Path(tempfile.mkdtemp(prefix="nf_probe_"))
    try:
        bindir = tmp / "DeepSeek Harness" / "resources" / "runtime" / "cli" / "bin"
        bindir.mkdir(parents=True, exist_ok=True)
        (bindir / "dsh.cmd").write_text("@echo off\r\n", encoding="utf-8")
        env_path = {"PATH": str(bindir), "PATHEXT": ".CMD;.EXE;.BAT"}
        asars = [str(p).replace("\\", "/") for p in app_probe.dsh_asar_candidates(env_path)]
        want = str(tmp / "DeepSeek Harness" / "resources" / "app.asar").replace("\\", "/")
        check("PATH 命中的 dsh 能反推 app.asar 候选（不写死盘符）", want in asars, asars)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    # ⑤ 空环境：不猜任何路径，返回空
    check("空环境 → 无候选（不编默认路径）",
          app_probe.dsh_install_dirs({}) == [] and app_probe.dsh_cli_candidates({}) == [],
          app_probe.dsh_install_dirs({}))

    print("-" * 60)
    print("通过 %d / 失败 %d" % (len(PASS), len(FAIL)))
    if FAIL:
        print("失败：" + "、".join(FAIL))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
