# -*- coding: utf-8 -*-
"""外部应用落点探测（2026-12-23 · 卡 9997f63c）。

绒花墨坊是公开应用：DSH 安装位置 / 外部 Agent 配置落点一律**按环境根动态解析**，
不写死任何本机路径，也不假定用户装在某一个盘：
  · 只从 LOCALAPPDATA / APPDATA / ProgramFiles / ProgramFiles(x86) / PATH / HOME
    以及显式 env 覆盖（NF_DSH_INSTALL / DSH_INSTALL_DIR）拼候选；
  · 找到就用找到的那条；找不到返回空候选结果，由调用方如实说“未检测到”，不猜、不造目录。
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

#: DSH 桌面版安装目录名（Electron 产品名；不是本机私有路径）
DSH_APP_DIRNAME = "DeepSeek Harness"

#: 桌面版 CLI 入口相对安装目录的位置（vendor 布局）
DSH_CLI_REL = ("resources", "runtime", "cli", "bin", "dsh.cmd")


def _dedupe(paths):
    out, seen = [], set()
    for p in paths:
        s = str(p or "").strip()
        if not s:
            continue
        key = s.replace("\\", "/").lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(s)
    return out


def env_roots(env=None):
    """从环境变量取根目录；缺失的根返回空串（调用方跳过，不补盘符）。"""
    e = os.environ if env is None else env
    home = str(e.get("USERPROFILE") or e.get("HOME") or "").strip()
    local = str(e.get("LOCALAPPDATA") or "").strip()
    if not local and home:
        local = str(Path(home) / "AppData" / "Local")
    appdata = str(e.get("APPDATA") or "").strip()
    if not appdata and home:
        appdata = str(Path(home) / "AppData" / "Roaming")
    pf = str(e.get("ProgramFiles") or e.get("PROGRAMFILES") or "").strip()
    pf86 = str(e.get("ProgramFiles(x86)") or e.get("PROGRAMFILES(X86)") or "").strip()
    return {
        "home": home,
        "localappdata": local,
        "appdata": appdata,
        "program_files": pf,
        "program_files_x86": pf86,
    }


def dsh_install_dirs(env=None):
    """DSH 安装目录候选（只从环境根拼，按存在顺序无关；调用方用 exists() 判）。"""
    e = os.environ if env is None else env
    roots = env_roots(e)
    cands = []
    for key in ("NF_DSH_INSTALL", "DSH_INSTALL_DIR"):
        v = str(e.get(key) or "").strip()
        if v:
            cands.append(Path(v))
    if roots["localappdata"]:
        cands.append(Path(roots["localappdata"]) / "Programs" / DSH_APP_DIRNAME)
    if roots["program_files"]:
        cands.append(Path(roots["program_files"]) / DSH_APP_DIRNAME)
    if roots["program_files_x86"]:
        cands.append(Path(roots["program_files_x86"]) / DSH_APP_DIRNAME)
    if roots["appdata"]:
        cands.append(Path(roots["appdata"]) / "Programs" / DSH_APP_DIRNAME)
    return [Path(p) for p in _dedupe([str(x) for x in cands])]


def dsh_cli_candidates(env=None):
    """DSH CLI 启动器候选（每个安装目录下 vendor 布局的 dsh.cmd）。"""
    return [d.joinpath(*DSH_CLI_REL) for d in dsh_install_dirs(env)]


def _install_dir_from_bin(found):
    """从 PATH 命中的 dsh 启动器反推安装根（.../resources/runtime/cli/bin/dsh.cmd）。"""
    p = Path(found)
    for parent in p.parents:
        if parent.name.lower() == "resources":
            return parent.parent
    return None


def dsh_asar_candidates(env=None):
    """DSH app.asar 候选：环境根安装目录 + PATH 里 dsh 反推的安装根。"""
    e = os.environ if env is None else env
    out = [d / "resources" / "app.asar" for d in dsh_install_dirs(e)]
    # PATH 探测：显式传 env 时只用它自己的 PATH（避免单测摸到本机 PATH）
    path_arg = None if env is None else str(e.get("PATH") or "")
    if path_arg is None or path_arg:
        for name in ("dsh", "dsh.cmd", "dsh.exe", "dsh.bat"):
            try:
                found = shutil.which(name, path=path_arg)
            except Exception:                                    # noqa: BLE001
                found = None
            if not found:
                continue
            inst = _install_dir_from_bin(found)
            if inst:
                out.append(inst / "resources" / "app.asar")
    return [Path(p) for p in _dedupe([str(x) for x in out])]
