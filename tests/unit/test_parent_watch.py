# -*- coding: utf-8 -*-
"""父进程退出回收（utils.parent_watch）回归锁。

锁三件事：当前进程活着；假 pid 判死；watchdog 在父进程不存在时调用 on_dead。
用法：python tests/unit/test_parent_watch.py
"""
import io
import os
import sys
import threading
import time
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from utils import parent_watch as pw                              # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           "  -> " + str(detail)[:200] if detail else ""))


def case_alive():
    check("当前进程判活", pw.pid_alive(os.getpid()) is True)
    check("假 pid 判死", pw.pid_alive(99999999) is False)
    check("0/负数判死", pw.pid_alive(0) is False and pw.pid_alive(-1) is False)


def case_watchdog():
    hit = threading.Event()
    t = pw.start_parent_watchdog(99999999, interval=0.05,
                                 on_dead=lambda: hit.set())
    check("watchdog 发现父进程不在 → 调 on_dead", hit.wait(1.5), hit.is_set())
    t.join(timeout=1.0)


def main():
    print("=" * 60)
    print("父进程退出回收")
    print("=" * 60)
    for fn in (case_alive, case_watchdog):
        print("--- %s ---" % fn.__name__)
        fn()
    print("-" * 60)
    print("通过 %d / 失败 %d" % (len(PASS), len(FAIL)))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
