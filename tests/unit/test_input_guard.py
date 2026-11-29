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

    print("\n=== G8 两个入口都要量（2026-11-29 真机补的洞）===")
    # 为什么这条最要紧：`_run_once` 是**非流式**入口，而 stage4 正文在
    # `dsh.text_writing=true`（出厂默认）下走的是 `run_text_task_stream`
    # → `_stream_once`。只挂在 `_run_once` 上 = 永远量不到真机最贵的那条路径
    # （stage4 占真机全部输入 token 的 80%、超线调用的 100%）。
    i_stream = dsh.find("def _stream_once(")
    check("G8a 有 _stream_once（流式入口存在）", i_stream > 0, i_stream)
    seg_stream = dsh[i_stream:] if i_stream > 0 else ""
    # 截到 _stream_once 之后的下一个方法定义，避免把 _run_once 的调用算进来
    nxt = seg_stream.find("\n    def ", 10)
    if nxt > 0:
        seg_stream = seg_stream[:nxt]
    i_g2 = seg_stream.find("self._guard_input(text, task_path)")
    i_s2 = seg_stream.find("proc = self._spawn(cmd, wd)")
    check("G8b 流式入口里也有预警调用", i_g2 > 0, i_g2)
    check("G8c 流式入口的预警也在 spawn 之前", 0 < i_g2 < i_s2,
          "guard@%s spawn@%s" % (i_g2, i_s2))
    check("G8d 两个入口各有一处预警（共 2 处）",
          dsh.count("self._guard_input(text, task_path)") == 2,
          dsh.count("self._guard_input(text, task_path)"))

    print("\n=== G9 预警结论要真的到得了调用方 ===")
    # 上一版的 `_guard` 拿了就丢（`_guard = self._guard_input(...)` 之后没人读），
    # 注释里承诺的“界面/账本能看到”是假的。判据：`_finish` 必须收 guard 参数，
    # 且确实把它写进结果 dict。
    check("G9a _finish 接受 guard 参数", "guard=None" in dsh)
    check("G9b 预警时结果里带 input_warn",
          'out["input_warn"] = guard' in dsh)
    check("G9c 不预警时不挂键（正常调用不该多字段）",
          "if guard and guard.get(\"warn\"):" in dsh)
    # 结构性判据（不数字面量）：两个入口里的 `_finish(...)` 调用**都必须**带 guard，
    # 否则某条收尾分支（超时 / 找不到 dsh / 正常结束）会把预警静默丢掉。
    # 之前这里是 `dsh.count("guard=_guard)") >= 6`，重排一下代码就会假绿/假红。
    import ast as _ast
    _tree = _ast.parse(dsh)
    _finish_calls = 0
    _finish_with_guard = 0
    for node in _ast.walk(_tree):
        if not isinstance(node, _ast.Call):
            continue
        fn = node.func
        if isinstance(fn, _ast.Attribute) and fn.attr == "_finish":
            _finish_calls += 1
            if any(kw.arg == "guard" for kw in node.keywords):
                _finish_with_guard += 1
    check("G9d 每一处 _finish 调用都带 guard（一条分支漏了就丢预警）",
          _finish_calls > 0 and _finish_calls == _finish_with_guard,
          "调用 %d 处 / 带 guard %d 处" % (_finish_calls, _finish_with_guard))
    # 反向：`_finish` 自己的签名里得有 guard，否则上面那些调用是 TypeErrror
    _finish_def = None
    for node in _ast.walk(_tree):
        if isinstance(node, _ast.FunctionDef) and node.name == "_finish":
            _finish_def = node
            break
    _has_guard_kw = bool(_finish_def) and any(
        a.arg == "guard" for a in (_finish_def.args.args + _finish_def.args.kwonlyargs))
    check("G9e _finish 的签名里真有 guard 形参", _has_guard_kw)

    print("\n=== G11 预警要落到调用方能看见的地方（否则等于没有）===")
    # 光挂进结果 dict 还不够：`stage4` 此前**没有任何一处**读 `input_warn`，
    # 于是“界面/账本能看到”只是注释里的一句话。判据：stage4 必须把它写进
    # progress（`/state` 与界面读的就是这个文件）。
    s4 = (ROOT / "scripts" / "stage4_writing.py").read_text(encoding="utf-8")
    check("G11a stage4 读了 input_warn", 'result.get("input_warn")' in s4)
    check("G11b 预警写进 progress 的 stages.4.input_warn",
          'setdefault("input_warn", {})' in s4)
    check("G11c 只记预警的那次（不预警不留痕）",
          'if isinstance(result, dict) and result.get("input_warn"):' in s4)

    print("\n=== G12 预警必须真的能出现在界面上（作者不看日志）===")
    # 三层缺一层，界面上就是空的：后端落盘 → /state 透出 → 前端翻成人话。
    api = (ROOT / "scripts" / "nf_api.py").read_text(encoding="utf-8")
    check("G12a /state 把 input_warn 交给界面（stage_status 是显式白名单）",
          'out["input_warn"] = st["input_warn"]' in api)
    app = (ROOT / "console" / "src" / "App.vue").read_text(encoding="utf-8")
    check("G12b 界面上有这一条（按章数汇总的徽标）",
          "inputWarnTitle(s.input_warn)" in app)
    check("G12c 徽标文案是中文人话",
          "章发送内容偏大" in app)
    # 反向：徽标里不许出现开发口径的词（作者明确要求“用人类能看懂的方式”）。
    # 判据只看**字符串字面量**，不看注释 —— 注释是给开发看的，写清单位口径是好事；
    # 用户看到的是引号里那些字。
    # 取函数体：从 `function inputWarnTitle` 到下一个顶层 `}`（行首无缩进）。
    _i = app.find("function inputWarnTitle")
    _j = app.find("\n}", _i) if _i >= 0 else -1
    body = app[_i:_j + 2] if _i >= 0 and _j > _i else ""
    # 只取**模板/字符串字面量**：反引号与双引号里的内容
    lits = re.findall(r"`([^`]*)`", body) + re.findall(r'"([^"]*)"', body)
    lits = [s for s in lits if len(s.strip()) >= 4]
    # 剥掉模板插值 `${...}` —— 那是变量名（ratio/est/med），不是显示给用户的字。
    lits = [re.sub(r"\$\{[^}]*\}", "", s) for s in lits]
    shown = " ".join(lits)          # 真正会显示给作者的那些文案
    bad_words = [w for w in ("token", "Token", "中位数", "est_tokens", "ratio")
                 if w in shown]
    check("G12d 界面上显示的文案不含开发词（token / 中位数 / 字段名）",
          bool(lits) and not bad_words, "命中 %s" % bad_words if bad_words else
          "共 %d 条文案" % len(lits))
    check("G12e 说明文字说清了“这一章会更贵”与常见原因",
          "更贵" in shown and "塞进" in shown, shown[:200])

    print("\n=== G10 失败提示不许指向已删除的引擎（F8）===")
    # hermes / direct 2026-11-25 已删除，make_client 遇到它们直接 RuntimeError。
    # 把它们写成“退路”= 让用户去改一个改了就跑不起来的配置。
    i_err = dsh.find("def _spawn_error")
    seg_err = dsh[i_err:i_err + 1200] if i_err > 0 else ""
    check("G10a 找不到 dsh 的提示不再推荐 hermes", "改回 hermes" not in seg_err,
          seg_err[:200])
    check("G10b 提示里给的是真实可行的退路（self）", "engine 改成 self" in seg_err,
          seg_err[:200])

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
