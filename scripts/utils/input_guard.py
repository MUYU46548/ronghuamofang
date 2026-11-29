# -*- coding: utf-8 -*-
"""输入量异常预警：**发请求之前**问一句，而不是发完再拦（2026-11-29）。

## 为什么不是“硬阈”

作者原话：“定了半路卡死反而更亏，钱回不来，东西拿不到。”

硬阈的问题不在阈值大小，在**判定的时机**：模型调用一旦发出去，token 已经在花，
此时再拦只是把钱扔了、正文也不要了。所以本模块只做两件事：

1. **发请求前**预估这次输入有多少 token（用已有的字符折算，偏保守）；
2. 超过**该阶段历史中位 5 倍**时，返回一个预警，由调用方决定“停下来问一次”
   还是“继续跑”。**自己绝不 raise、绝不阻断。**

## 为什么阈值是相对的

真机 `logs/runs.db` 的实测分布（同一台机器、同一本书）：

    stage  次数   中位      P90       最大
    1       9    89,371  1,207,585  1,207,585
    2      20    27,464    176,178    634,442
    3       9    25,681  1,750,936  1,750,936
    4      63    68,230  1,413,801  3,376,680
    5       3    64,896    100,823    100,823
    6       7    42,217     76,577     76,577

中位 2.6~8.9 万，P90 却有 17~175 万 —— **差 20 倍**。一个全局常数要么拦掉真实任务
（50 万会拦下 stage1/3/4 的正常量级），要么对 stage2/5/6 形同虚设。
所以基准只能取“该阶段自己的历史中位”。

而 stage4 最大那次 337 万 token 的**输出只有 3 万**——花 100 倍的钱买了个小结果，
这正是该被问一句的那种请求。

## 边界

- 样本不足（该阶段历史 < MIN_SAMPLES 次）时**不预警**：拿 1-2 个样本算中位没有意义，
  宁可放过，也不要第一次跑就给人乱弹窗。
- 预估**偏保守**（1 token ≈ 1.5 字符 → 估多不估少）：预警宁可早一点，也不要漏。
"""
from __future__ import annotations

from pathlib import Path

#: 预警倍数：超过该阶段历史中位的这么多倍就提示一次。
#: 取 5 的依据：真机正常章节的输入落在中位附近（±2 倍内），
#: 而 337 万那次是中位的 49 倍 —— 5 倍足以把“异常”和“这章特别长”分开。
WARN_RATIO = 5.0

#: 该阶段至少要有这么多次历史调用，才拿中位当基准。
MIN_SAMPLES = 5

#: 兜底折算（与 scripts/estimate_tokens.py 的 DEFAULT_CHARS_PER_TOKEN 同值）。
#: 不 import 它是因为那个模块会读 config/project.yaml，预警不该有副作用。
DEFAULT_CHARS_PER_TOKEN = 1.5


def estimate_input_tokens(text_len: int, chars_per_token: float = DEFAULT_CHARS_PER_TOKEN) -> int:
    """把“这次要发出去多少字符”折算成 token（偏保守：估多不估少）。"""
    try:
        cpt = float(chars_per_token) or DEFAULT_CHARS_PER_TOKEN
    except (TypeError, ValueError):
        cpt = DEFAULT_CHARS_PER_TOKEN
    return int(max(0, int(text_len)) / cpt)


def check_input_size(stage, est_tokens, db=None, *, ratio: float = WARN_RATIO,
                     min_samples: int = MIN_SAMPLES):
    """比一比“这次要发多少”与“这个阶段平时发多少”。

    返回 dict（**永不抛错**，永不阻断）：

        {
          "ok": True/False,      # ok=False 只表示“值得问一句”，不是失败
          "warn": bool,          # 语义化别名，调用方读这个
          "est_tokens": int,
          "median": int|None, "p90": int|None, "n": int,
          "ratio_actual": float|None,
          "reason": str,         # 给人看的一句话（含具体数字）
        }

    `db` 传 None 时直接返回 warn=False（没有历史就没有基准，宁可放过）。
    """
    # 估值为坏输入（None / "" / "abc" / 负数 / 天文数字）时一律收敛成 0：
    # 预警是旁路设施，它自己**不许抛**，也不许因为一个脏值就报“异常”。
    # 上限 1e12 是“任何真实请求都到不了”的量级 —— 超过了就说明传进来的是脏值，
    # 而不是实际要发的量（真机最大一次 337 万）。
    _est = _coerce_tokens(est_tokens)
    out = {"ok": True, "warn": False, "est_tokens": _est,
           "median": None, "p90": None, "n": 0, "ratio_actual": None, "reason": ""}
    try:
        if db is None:
            out["reason"] = "没有历史账本，不做预警"
            return out
        st = db.input_token_stats(stage=stage)
        out.update({"median": st.get("median"), "p90": st.get("p90"), "n": st.get("n", 0)})
        if not st.get("median") or st.get("n", 0) < int(min_samples):
            out["reason"] = ("该阶段历史只有 %d 次调用（不足 %d 次），不预警"
                             % (st.get("n", 0), int(min_samples)))
            return out
        actual = float(out["est_tokens"]) / float(st["median"])
        out["ratio_actual"] = round(actual, 2)
        if actual >= float(ratio):
            out["ok"] = False
            out["warn"] = True
            out["reason"] = (
                "这次要发约 %s token，是该阶段历史中位（%s）的 %.1f 倍 —— 超过 %.0f 倍预警线。"
                "常见原因：上下文（设定/前文/参考稿）被整份塞进来了，或者任务书写得太长。"
                "继续跑也能跑，只是这一轮会明显更贵。"
                % (_w(out["est_tokens"]), _w(st["median"]), actual, float(ratio)))
        else:
            out["reason"] = ("这次约 %s token，是该阶段历史中位（%s）的 %.1f 倍，正常"
                             % (_w(out["est_tokens"]), _w(st["median"]), actual))
    except Exception as e:                                   # noqa: BLE001
        # 预警是辅助设施 —— 它自己坏掉绝不能连累主流程
        out.update({"ok": True, "warn": False,
                    "reason": "预警计算失败（不影响运行）：%s: %s"
                              % (type(e).__name__, str(e)[:120])})
    return out


#: 预估 token 的合理上限：任何真实请求都到不了这个量级（真机最大 337 万）。
#: 超过它 = 调用方传了脏值，按 0 处理，不预警。
MAX_PLAUSIBLE_TOKENS = 10 ** 12


def _coerce_tokens(v):
    """把估值收敛成一个可信的非负整数；脏值 → 0（**永不抛**）。"""
    try:
        n = int(float(v or 0))
    except (TypeError, ValueError):
        return 0
    if n < 0 or n > MAX_PLAUSIBLE_TOKENS:
        return 0
    return n


def _w(n):
    """人读的小数字：12345 → 1.2 万。"""
    try:
        v = float(n)
    except (TypeError, ValueError):
        return str(n)
    if v >= 1e8:
        return "%.1f 亿" % (v / 1e8)
    if v >= 1e4:
        return "%.1f 万" % (v / 1e4)
    return "%d" % int(v)


def task_text_chars(task_text: str, extra_files=None, cap_per_file=None) -> int:
    """一次任务**实际要发出去**的字符数：任务书正文 + 它内联/引用的输入文件。

    口径说明（为什么这样算）：
      · 任务书正文（`task_text`）一定会发出去，直接算长度；
      · `extra_files` 是任务书里**内联**的输入文件路径列表（墨坊会把这些内容拼进
        任务书，见 `_inline_inputs`）—— 它们也算进“要发出去的字符”；
      · `cap_per_file` 给了就按它截断（与流水线内联时的截断保持一致，
        否则预估会比真实请求大得多、天天误报）。

    读不到的文件跳过（不抛）—— 预估少一点是可以接受的，抛错不行。
    """
    n = len(task_text or "")
    for p in (extra_files or []):
        try:
            fp = Path(p)
            if not fp.is_file():
                continue
            txt = fp.read_text(encoding="utf-8", errors="replace")
            if cap_per_file:
                txt = txt[: int(cap_per_file)]
            n += len(txt)
        except Exception:                                    # noqa: BLE001
            continue
    return n
