# -*- coding: utf-8 -*-
"""输入量异常预警：发请求**之前**比一比，绝不半路卡死（2026-11-29，作者 A+A）。

## 作者原话与它决定的形态

> “定了半路卡死反而更亏，钱回不来，东西拿不到。”
> “不设硬阈，只设异常预警——发请求前预估输入，超过该阶段历史中位 5 倍就停一次等你确认。”

所以这个功能的**形状**本身就是判据：

1. **判定必须在发请求之前**（`_run_once` 里 spawn 之前量 `text`）——
   发完再拦只是把钱扔了；
2. **永不阻断**：`check_input_size` 只返回数据，`ok=False` 的意思是“值得问一句”，
   不是失败。任何异常都收敛成 `warn=False`；
3. **阈值相对各自阶段的历史中位**，不是全局常数 —— 真机六阶段中位 2.6~8.9 万、
   P90 17~175 万，一个常数要么误杀（50 万会拦 stage1/3/4 的正常量级），
   要么形同虚设（对 stage2/5/6 太宽）。

## 判据

- G1 没账本 / 样本不足 → 不预警（宁可放过，也不拿 2 个样本算中位乱弹窗）
- G2 中位 5 倍是分界线（4.4 倍不报、5.1 倍报）
- G3 真机那次 337 万（49 倍）必须报
- G4 **永不抛错**：传垃圾输入也返回 warn=False
- G5 `input_guard` 不写任何文件、不建表（纯读旁路）
- G6 `dsh_client` 的预警确实在 `_spawn` **之前**（顺序判据，最要紧的一条）

用法：python tests/unit/test_input_guard.py
"""
import io
import os
import re
import sqlite3
import sys
import tempfile
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  -> " + str(detail)[:200]) if detail else ""))


def _fake_ledger(median=68000):
    """内存账本：不碰磁盘。"""
    from utils.db import _ReadOnlyLedger
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE cost_log (id INTEGER PRIMARY KEY, stage INT, tokens_in INT)")
    # 造 20 条：10 条在中位附近、其余形成一个分布
    for i in range(20):
        con.execute("INSERT INTO cost_log (stage, tokens_in) VALUES (4, ?)",
                    (median + i * 1000,))
    con.commit()
    return _ReadOnlyLedger(con)


def main():
    print("=== 输入量异常预警（作者 A+A：相对中位 5 倍，只预警不阻断）===")
    from utils import input_guard as ig

    print("\n=== G1 没有基准就不预警 ===")
    r = ig.check_input_size(4, 99_000_000, None)
    check("G1a 没有账本 → warn=False", r["warn"] is False, r["reason"])
    check("G1b 没有账本 → ok=True（不是失败）", r["ok"] is True, r["reason"])
    led = _fake_ledger()
    r = ig.check_input_size(5, 99_000_000, led)   # stage5 在这个假账本里 0 条
    check("G1c 该阶段 0 样本 → warn=False", r["warn"] is False, r["reason"])
    check("G1d 理由里说清样本不足", "不足" in r["reason"] or "0 次" in r["reason"], r["reason"])

    print("\n=== G2 中位 5 倍是分界线 ===")
    med = led.input_token_stats(stage=4)["median"]
    check("G2a 假账本中位可读", med is not None and med > 0, med)
    r44 = ig.check_input_size(4, int(med * 4.4), led)
    r51 = ig.check_input_size(4, int(med * 5.1), led)
    check("G2b 4.4 倍 → 不预警", r44["warn"] is False, r44.get("ratio_actual"))
    check("G2c 5.1 倍 → 预警", r51["warn"] is True, r51.get("ratio_actual"))
    check("G2d 预警理由里带具体倍数", "倍" in r51["reason"], r51["reason"][:80])

    print("\n=== G3 真机那次 337 万必须报 ===")
    r = ig.check_input_size(4, 3_376_680, led)
    check("G3a 337 万 → 预警", r["warn"] is True, r.get("ratio_actual"))
    check("G3b 倍数确实很大（>10）", (r.get("ratio_actual") or 0) > 10, r.get("ratio_actual"))
    check("G3c 理由里点了“上下文被整份塞进来”这类原因",
          "上下文" in r["reason"] or "任务书" in r["reason"], r["reason"][:100])

    print("\n=== G4 永不抛错（预警是旁路设施）===")
    for bad in (None, "", "abc", -1, 0, 1e18):
        try:
            rr = ig.check_input_size(4, bad, led)
            ok = isinstance(rr, dict) and rr.get("warn") is False
        except Exception as e:                                # noqa: BLE001
            ok, rr = False, e
        check("G4 输入 %r → 不抛且不预警" % (bad,), ok, rr)

    class _Boom:
        def input_token_stats(self, stage=None, sample=200):
            raise RuntimeError("账本坏了")

    try:
        rr = ig.check_input_size(4, 123, _Boom())
        check("G4b 账本自己报错 → 不抛且不预警",
              rr.get("warn") is False and "预警" in rr.get("reason", ""), rr.get("reason"))
    except Exception as e:                                    # noqa: BLE001
        check("G4b 账本自己报错 → 不抛且不预警", False, e)

    print("\n=== G5 input_guard 是纯读旁路（不建表、不写盘）===")
    src = (ROOT / "scripts" / "utils" / "input_guard.py").read_text(encoding="utf-8")
    check("G5a 不 import RunDB（那会 mkdir+建表）", "RunDB" not in src)
    check("G5b 没有 mkdir / write_text / open(...,'w')",
          not re.search(r"mkdir|write_text|open\([^)]*['\"]w", src))
    check("G5c 文档里写清了“只预警不阻断”", "绝不" in src or "只预警" in src or "不阻断" in src)

    print("\n=== G6 最要紧：预警在 _spawn 之前（顺序判据）===")
    dsh = (ROOT / "scripts" / "utils" / "dsh_client.py").read_text(encoding="utf-8")
    i_guard = dsh.find("self._guard_input(text, task_path)")
    i_spawn = dsh.find("proc = self._spawn(cmd, wd)")
    check("G6a dsh_client 里有预警调用", i_guard > 0, i_guard)
    check("G6b dsh_client 里有 spawn", i_spawn > 0, i_spawn)
    check("G6c 预警**在** spawn 之前（发请求前就量好了）",
          0 < i_guard < i_spawn, "guard@%d spawn@%d" % (i_guard, i_spawn))
    check("G6d 预警用的是实际要发出的 text（不是估算的文件大小）",
          "_guard_input(text," in dsh)
    # 反向：如果把预警挪到 spawn 之后，顺序判据必须红
    tail = dsh[i_spawn:]
    check("G6e 反向：spawn 之后不应再有预警调用",
          "self._guard_input(text, task_path)" not in tail)

    print("\n=== G7 字符折算偏保守 ===")
    check("G7a 1 token ≈ 1.5 字符", ig.estimate_input_tokens(1500) == 1000,
          ig.estimate_input_tokens(1500))
    check("G7b 批大目录时估多不估少",
          ig.estimate_input_tokens(750_000) >= 500_000, ig.estimate_input_tokens(750_000))

    print("\n" + "=" * 62)
    print("合计: %d 通过 / %d 失败" % (len(PASS), len(FAIL)))
    if FAIL:
        print("未通过：" + "；".join(FAIL))
    print("=" * 62)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
