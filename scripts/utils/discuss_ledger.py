# -*- coding: utf-8 -*-
"""讨论账：把墨坊自己写下的讨论数据聚成一屏（只读）。

## 只认墨坊自己的数据，不认任何外部格式

本模块是**随包发布**的产品模块（`console/package.json:67` 把 scripts/ 整目录打进
payload/scripts），所以它的输入形状必须由墨坊代码保证，不能假设用户会写某种
front-matter、某种标题版式、某个目录布局。唯一合法数据源是墨坊自己写的：

| 文件 | 谁写 | 字段 |
|---|---|---|
| `data/discuss/<章>/<主题>.json` | `utils/discussion.py` | topic / status / rounds / decided_at / constraints |
| `data/discuss/<章>/<主题>.md` | `utils/discussion.py` | 轮次正文，定稿由作者写 `【结论】` |
| `data/discuss/<章>/<主题>.actions.json` | `utils/discuss_actions.py` | items[] 的 id / kind / why / status / reason |

字段名与取值全部以那两处代码为准，本模块不新增、不改写、不推断。
用户的历史讨论若在 Word / 笔记里，那是**迁移工具**的事，不属于产品包
（见仓库外的一次性脚本），产品不对任何未定义格式负责。

## 边界

- 只读：不写 `data/discuss`，只**新增** `ledger.json` / `ledger.md`，默认 `--dry-run`。
- 不调模型。
- 空主题（`rounds=0` 或 constraints 为空）**照实列出**：它是"讨论了但没落地"的证据，
  不能当成没有这条路。
- 驳回项没有 `reason` 就标 `reason_missing`，不当成一条正常驳回。

用法：
    python -m utils.discuss_ledger --root <墨坊根> --out data/ledger --write
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

BUCKET_DECIDED = "decided"
BUCKET_REJECTED = "rejected"
BUCKET_PENDING = "pending"

BUCKET_LABELS = {
    BUCKET_DECIDED: "已定口径",
    BUCKET_REJECTED: "已被否",
    BUCKET_PENDING: "未决建议",
}

DIM_LABELS = {
    "must": "必须发生",
    "must_not": "绝不发生",
    "voice": "人物口吻",
    "foreshadow_plant": "要埋的伏笔",
    "foreshadow_payoff": "要揭的伏笔",
    "authority": "裁判源",
}

#: 正文结论标记。`discussion.py` 的讨论稿由作者手写这一行，格式为行首 `【结论】`。
_CONCLUSION = re.compile(r"^[ \t>]*【结论】\s*[：:]?\s*(.+)$", re.M)

#: 建议状态里只有这两种进账：pending 待处理，dismissed 已被否。
STATUS_BUCKET = {"pending": BUCKET_PENDING, "dismissed": BUCKET_REJECTED}


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="replace")


def _entry(chapter, topic, bucket, kind, claim, ref, seq, **extra):
    e = {
        "id": seq,
        "bucket": bucket,
        "kind": kind,
        "chapter": chapter,
        "topic": topic,
        "claim": (claim or "").strip(),
        "ref": ref,
        "at": extra.pop("at", "") or "",
    }
    e.update(extra)
    return e


def parse_discuss(root):
    """读 `<root>/data/discuss/<章>/`。返回 (entries, empty_topics, broken)。"""
    entries, empty_topics, broken = [], [], []
    base = Path(root) / "data" / "discuss"
    if not base.is_dir():
        return entries, empty_topics, broken

    for jp in sorted(base.glob("*/*.json")):
        if jp.name.endswith(".actions.json"):
            continue
        try:
            data = json.loads(_read(jp) or "{}")
        except ValueError:
            broken.append((str(jp.relative_to(base)), "JSON 解析失败"))
            continue
        if not isinstance(data, dict):
            broken.append((str(jp.relative_to(base)), "顶层不是对象"))
            continue
        chapter = str(data.get("chapter") or jp.parent.name)
        topic = str(data.get("topic") or jp.stem)
        ref = "第 %s 章 / %s" % (chapter, topic)
        at = str(data.get("decided_at") or "")
        got = 0

        cons = data.get("constraints") or {}
        if isinstance(cons, dict):
            for dim, vals in cons.items():
                for i, v in enumerate(vals or []):
                    if not str(v).strip():
                        continue
                    got += 1
                    entries.append(_entry(
                        chapter, topic, BUCKET_DECIDED,
                        DIM_LABELS.get(dim, dim), str(v), ref,
                        "cons:%s:%s:%d" % (chapter, jp.stem, i), at=at,
                    ))

        md = jp.with_suffix(".md")
        if md.exists():
            for i, m in enumerate(_CONCLUSION.finditer(_read(md))):
                got += 1
                entries.append(_entry(
                    chapter, topic, BUCKET_DECIDED, "正文结论",
                    m.group(1).strip(), ref,
                    "md:%s:%s:%d" % (chapter, jp.stem, i), at=at,
                ))

        if got == 0:
            empty_topics.append({
                "chapter": chapter, "topic": topic,
                "rounds": data.get("rounds", 0),
                "status": str(data.get("status") or ""),
            })

    for ap in sorted(base.glob("*/*.actions.json")):
        try:
            data = json.loads(_read(ap) or "{}")
        except ValueError:
            broken.append((str(ap.relative_to(base)), "JSON 解析失败"))
            continue
        if not isinstance(data, dict):
            continue
        chapter = str(data.get("chapter") or ap.parent.name)
        topic = str(data.get("topic") or ap.name.split(".actions")[0])
        ref = "第 %s 章 / %s" % (chapter, topic)
        for i, it in enumerate(data.get("items") or []):
            if not isinstance(it, dict):
                continue
            bucket = STATUS_BUCKET.get(str(it.get("status") or ""))
            if not bucket:
                continue
            entries.append(_entry(
                chapter, topic, bucket, str(it.get("kind") or "建议"),
                str(it.get("why") or ""), ref,
                str(it.get("id") or "act:%s:%d" % (ap.stem, i)),
                at=str(it.get("at") or it.get("dismissed_at") or ""),
                reason=str(it.get("reason") or "").strip(),
                reason_missing=(bucket == BUCKET_REJECTED
                                and not str(it.get("reason") or "").strip()),
            ))
    return entries, empty_topics, broken


def collect(root="."):
    entries, empty_topics, broken = parse_discuss(root)
    counts = {}
    for e in entries:
        counts[e["bucket"]] = counts.get(e["bucket"], 0) + 1
    counts["reason_missing"] = sum(1 for e in entries if e.get("reason_missing"))
    counts["total"] = len(entries)
    return {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "entries": entries,
        "counts": counts,
        "empty_topics": empty_topics,
        "broken": broken,
    }


def render_md(report):
    c = report["counts"]
    lines = [
        "# 讨论账",
        "",
        "- 生成时间：%s" % report["generated_at"],
        "- 总条目：%d（已定 %d / 已否 %d / 未决 %d）"
        % (c.get("total", 0), c.get(BUCKET_DECIDED, 0),
           c.get(BUCKET_REJECTED, 0), c.get(BUCKET_PENDING, 0)),
        "",
    ]
    for bucket in (BUCKET_DECIDED, BUCKET_REJECTED, BUCKET_PENDING):
        rows = [e for e in report["entries"] if e["bucket"] == bucket]
        if not rows:
            continue
        lines.append("## %s（%d）" % (BUCKET_LABELS[bucket], len(rows)))
        lines.append("")
        for e in rows:
            flag = " ⚠ 没有记理由，下次还会被重提" if e.get("reason_missing") else ""
            why = ("  \n  理由：%s" % _clip(e.get("reason"), 200)) if e.get("reason") else ""
            lines.append("- **[%s]** %s%s%s  \n  ← %s"
                         % (e["kind"], _clip(e["claim"], 300) or "(空)", flag, why,
                            e["ref"]))
        lines.append("")

    if report["empty_topics"]:
        lines.append("## 建了标题但零轮落地（讨论了，但没有约束）")
        lines.append("")
        for t in report["empty_topics"]:
            lines.append("- 第 %s 章《%s》 rounds=%s status=%s"
                         % (t["chapter"], t["topic"], t["rounds"], t["status"]))
        lines.append("")

    if report["broken"]:
        lines.append("## 读不了的文件")
        lines.append("")
        for name, why in report["broken"]:
            lines.append("- %s —— %s" % (name, why))
        lines.append("")

    if c.get("reason_missing"):
        lines.append("> ⚠ %d 条驳回没记理由。" % c["reason_missing"])
    return "\n".join(lines)


def _clip(text, n):
    s = " ".join((text or "").split())
    return s if len(s) <= n else s[:n] + "…"


def write_out(report, out_dir):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    a = out_dir / "ledger.json"
    b = out_dir / "ledger.md"
    a.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    b.write_text(render_md(report), encoding="utf-8")
    return [a, b]


def main(argv=None):
    ap = argparse.ArgumentParser(description="讨论账（只读，默认 dry-run）")
    ap.add_argument("--root", default=".", help="墨坊根（读 data/discuss）")
    ap.add_argument("--out", default="data/ledger", help="输出目录（只新增）")
    ap.add_argument("--write", action="store_true", help="落盘；不给就只打印统计")
    a = ap.parse_args(argv)

    rep = collect(a.root)
    c = rep["counts"]
    print("总条目 %d | 已定 %d | 已否 %d | 未决 %d | 驳回缺理由 %d | 空主题 %d | 读不了 %d"
          % (c.get("total", 0), c.get(BUCKET_DECIDED, 0), c.get(BUCKET_REJECTED, 0),
             c.get(BUCKET_PENDING, 0), c.get("reason_missing", 0),
             len(rep["empty_topics"]), len(rep["broken"])))
    if not a.write:
        print("dry-run：未落盘（加 --write 才写 %s）" % a.out)
        return 0
    for p in write_out(rep, a.out):
        print("已写 %s" % p)
    return 0


if __name__ == "__main__":
    sys.exit(main())
