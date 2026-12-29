# -*- coding: utf-8 -*-
"""父进程退出回收（2026-12-29，卡 f0d45854）。

MCP 桥代拉的 nf_api 以前是 DETACHED，桥退出后它还活着 —— 用户说“人死了还在呼吸”。
桥拉起时传 `--parent-pid <桥 pid>`；nf_api 起一个守护线程每 5 秒看一眼父进程，
父进程没了就自停。桌面端自己拉起的 nf_api 不传这个参数，行为不变。
"""
from __future__ import annotations

import os
import threading
import time


def pid_alive(pid: int) -> bool:
    """进程是否还活着（Windows 用 OpenProcess/GetExitCodeProcess，POSIX 用 kill 0）。"""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes
            SYNCHRONIZE = 0x00100000
            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            k32 = ctypes.windll.kernel32
            handle = k32.OpenProcess(SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION,
                                     False, pid)
            if not handle:
                return False
            try:
                code = wintypes.DWORD()
                ok = k32.GetExitCodeProcess(handle, ctypes.byref(code))
                return bool(ok) and code.value == 259      # STILL_ACTIVE
            finally:
                k32.CloseHandle(handle)
        except Exception:                                       # noqa: BLE001
            return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def start_parent_watchdog(parent_pid: int, interval: float = 5.0,
                          on_dead=None, log=print) -> threading.Thread:
    """守护线程：父进程退出后调 on_dead（默认打印并 os._exit(0)）。"""
    def _default_dead():
        try:
            log("[nf_api] 父进程（MCP 桥）已退出 —— 本服务自停，不留后台")
        finally:
            os._exit(0)

    dead = on_dead or _default_dead

    def _loop():
        while True:
            time.sleep(max(0.05, float(interval)))
            if not pid_alive(parent_pid):
                dead()
                return

    t = threading.Thread(target=_loop, name="nf-parent-watch", daemon=True)
    t.start()
    return t


__all__ = ["pid_alive", "start_parent_watchdog"]
