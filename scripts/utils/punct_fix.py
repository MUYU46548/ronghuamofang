# -*- coding: utf-8 -*-
"""成品标点修复：stage7 出完 docx 之后的**最后一道标点闸**（默认开启）。

## 为什么要这一层

作者 2026-12-06 的原话：

> “防止 AI 瞎搞标点，而且前面的判据全没抓出来，相当于最后阶段的成品把关。”

前面的判据都在管**结构**（字数、六项指标、引句命中），没有一条在管**成品里的标点形态与字体**：
半角 `"` 在 Word 里按西文字体排（一根直杠）、破折号/省略号字符是对的但没走中文字体、
直角引号整章当对话号。这些在 md 层看不出来，只有成品 docx 里肉眼可见。

## 三层分工（规则只有一份实现）

| 层 | 谁做 | 干什么 |
|---|---|---|
| 形态 | `utils.text_norm` | 半角→全角、直角→“”、`...`→`……`、`—`→`——`、括号/重复标点/零宽字符 |
| 文档 | `utils.docx_punct` | 把整段结果按字符对齐回 run（Word 会把引号拆成独立 run）+ 给标点 run 补中文字体 |
| 配置 | 本模块 | 开关 / 字体 / 是否补字体 / 追加规则 / 配不平时怎么办 |

## 用户可改的（`config/system.yaml` 的 `output.punct_fix`）

```yaml
output:
  punct_fix:
    enabled: true          # 默认开；关掉就完全不动成品
    fix_font: true         # 除形态外，还修标点所在 run 的中文字体
    font: ""               # 空 = 按段落样式自己声明的中文字体（兜底宋体）
    on_unbalanced: warn    # warn = 只警告；fail = 当失败（成品删除，与“校验不过不出文件”一致）
    extra_literal:         # 在我们的默认方案之上追加字面替换（按顺序，只做整串替换）
      - {from: "…—", to: "……"}
```

**默认方案就是我们的脚本**：`enabled` 不写等于 true；写 `false` 才关。

## 边界

- 只动标点与被标点影响的字体槽位，汉字/西文一个不碰；
- 幂等：洗第二遍 `changed=False`，不写盘；
- 配不平的引号**不猜**：进 warnings（`on_unbalanced=fail` 时才拦），宁可留脏也不造错；
- `.docx` 是不可再生成品：本模块在 stage7 里是**洗它自己刚生成的那份**，不碰用户手改的成品；
  手改过的成品请用 `scripts/docx_punct.py <文件>` 另存修订版。
"""

from __future__ import annotations

from pathlib import Path

#: 出厂默认（改这里等于改产品默认；用户配置只做覆盖）
DEFAULTS = {
    "enabled": True,
    "fix_font": True,
    "font": "",
    "on_unbalanced": "warn",
    "extra_literal": [],
}

VALID_UNBALANCED = ("warn", "fail")


def load_config(cfg=None, root="."):
    """读配置：`config/system.yaml` 的 `output.punct_fix`（缺项用出厂默认）。"""
    raw = {}
    if isinstance(cfg, dict):
        out_sec = cfg.get("output")
        if isinstance(out_sec, dict):
            val = out_sec.get("punct_fix")
            if isinstance(val, dict):
                raw = val
    opts = dict(DEFAULTS)
    if "enabled" in raw:
        opts["enabled"] = bool(raw["enabled"])
    if "fix_font" in raw:
        opts["fix_font"] = bool(raw["fix_font"])
    if "font" in raw:
        opts["font"] = str(raw["font"] or "").strip()
    if "on_unbalanced" in raw:
        v = str(raw["on_unbalanced"] or "").strip().lower()
        opts["on_unbalanced"] = v if v in VALID_UNBALANCED else DEFAULTS["on_unbalanced"]
    rules = raw.get("extra_literal")
    if isinstance(rules, list):
        clean = []
        for it in rules:
            if isinstance(it, dict) and it.get("from") and it.get("to") is not None:
                clean.append({"from": str(it["from"]), "to": str(it["to"])})
        opts["extra_literal"] = clean[:50]
    return opts


def apply_literal(text, rules):
    """追加的字面替换（用户自定义）。返回 `(新文本, 每条替换次数)`。

    顺序敏感、只做整串替换 —— 不做正则、不做大小写折叠：这是“偏好”，不是“判据”。
    """
    counts = {}
    out = str(text or "")
    for rule in rules or []:
        a, b = str(rule.get("from") or ""), str(rule.get("to") or "")
        if not a:
            continue
        n = out.count(a)
        if n:
            out = out.replace(a, b)
            counts[a] = n
    return out, counts


def fix_docx(path, opts, dry_run=False):
    """洗一个 docx（默认原地）。返回 `{ok, report, error}`；`report` 是 `docx_punct.Report`。"""
    try:
        from utils.docx_punct import normalize_docx_file
    except Exception as exc:                                   # noqa: BLE001
        return {"ok": False, "error": "docx 标点模块不可用（%s: %s）"
                % (type(exc).__name__, exc), "report": None}
    p = Path(path)
    if not p.exists():
        return {"ok": False, "error": "文件不存在：%s" % p, "report": None}
    font = (opts or {}).get("font") or None
    fix_font = bool((opts or {}).get("fix_font", True))
    try:
        report = normalize_docx_file(str(p), out=str(p), font=font,
                                     dry_run=dry_run, fix_font=fix_font)
    except Exception as exc:                                   # noqa: BLE001
        return {"ok": False, "error": "清洗失败（%s: %s）" % (type(exc).__name__, exc),
                "report": None}
    return {"ok": True, "error": "", "report": report}


def summary(report, opts=None):
    """一行摘要（写进日志/进度用）：改了哪几类、多少处、还剩什么。"""
    if report is None:
        return "标点修复：未执行"
    counts = getattr(report, "counts", {}) or {}
    parts = ["%s %d" % (k, v) for k, v in sorted(counts.items(), key=lambda kv: -kv[1])]
    line = "标点修复：%d 段里改了 %d 段" % (
        getattr(report, "paragraphs", 0), getattr(report, "changed_paragraphs", 0))
    if parts:
        line += "（%s）" % "、".join(parts[:5])
    if getattr(report, "runs_fonted", 0):
        line += "；补中文字体 %d 处" % report.runs_fonted
    residual = getattr(report, "residual", {}) or {}
    if residual:
        line += "；残留：%s" % "、".join("%s %d" % (k, v) for k, v in residual.items())
    warns = getattr(report, "warnings", []) or []
    if warns:
        line += "；%d 条要人眼看（%s）" % (len(warns), warns[0][:40])
    return line


def should_block(report, opts):
    """按配置决定“配不平/有残留”要不要当失败。返回 `(block, reason)`。"""
    if report is None:
        return False, ""
    if str((opts or {}).get("on_unbalanced") or "warn") != "fail":
        return False, ""
    residual = getattr(report, "residual", {}) or {}
    if residual:
        return True, "残留未配平的引号：%s" % "、".join(
            "%s %d" % (k, v) for k, v in residual.items())
    return False, ""
