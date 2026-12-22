# -*- coding: utf-8 -*-
"""裁判源独立模块的单测。零 token、零 IO、不碰任何真实数据。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from utils import evidence_authority as ea  # noqa: E402

passed = 0
failed = 0


def check(name, cond, detail=""):
    global passed, failed
    if cond:
        passed += 1
        print("PASS  " + name)
    else:
        failed += 1
        print("FAIL  " + name + (" :: " + detail if detail else ""))


# ---- 顺序：已发表正文 > 设定词条 > 年表 > 本书旧稿
check("rank 顺序 quote>setting>judge>outline",
      ea.SOURCE_RANK["quote"] > ea.SOURCE_RANK["setting"] >
      ea.SOURCE_RANK["judge"] > ea.SOURCE_RANK["outline"])
check("rank_source 带标签",
      ea.rank_source("quote") == (3, "已发表正文"))
check("别名归一 published→quote",
      ea.normalize("Published") == "quote")

# ---- 成对裁定
r = ea.resolve({"source": "setting", "text": "前颈"},
               {"source": "outline", "text": "后颈"})
check("设定词条 胜 旧稿 → left", r["verdict"] == "left" and
      r["winner"]["text"] == "前颈", str(r))

r = ea.resolve({"source": "quote", "text": "已发表正文里有这句"},
               {"source": "setting", "text": "词条说另一句"})
check("已发表正文 胜 设定词条 → left", r["verdict"] == "left", str(r))
check("reason 说清谁压谁", "高于" in r["reason"], r["reason"])

# ---- 年表 vs 旧稿（D1 时间线那种）
r = ea.resolve({"source": "judge", "text": "2025-11 收编"},
               {"source": "outline", "text": "三个月前"})
check("年表 胜 旧稿", r["verdict"] == "left", str(r))

# ---- 诚实边界：同级不判
r = ea.resolve({"source": "setting", "text": "甲说"},
               {"source": "setting", "text": "乙说"})
check("同源不判 → tie", r["verdict"] == "tie" and r["winner"] is None, str(r))

# ---- 诚实边界：未知源不判（不许静默降级）
r = ea.resolve({"source": "typo_kind", "text": "?"},
               {"source": "quote", "text": "原文"})
check("未知源 → unknown", r["verdict"] == "unknown" and r["winner"] is None, str(r))
check("rank_source 未知返回 (None,None)", ea.rank_source("瞎写") == (None, None))

# ---- 多条
items = [
    {"source": "outline", "text": "旧稿"},
    {"source": "quote", "text": "已发表"},
    {"source": "setting", "text": "词条"},
]
r = ea.resolve_many(items)
check("多条选最高 → picked index=1",
      r["verdict"] == "picked" and r["index"] == 1 and
      r["winner"]["text"] == "已发表", str(r))

r = ea.resolve_many([
    {"source": "setting", "text": "甲"},
    {"source": "setting", "text": "乙"},
])
check("多条同级 → tie", r["verdict"] == "tie" and r["winner"] is None, str(r))

r = ea.resolve_many([{"source": "nope", "text": "x"}])
check("多条含未知 → unknown", r["verdict"] == "unknown", str(r))

# ---- 空输入不崩
check("空列表不崩", ea.resolve_many([])["verdict"] == "tie")
check("None 源不崩", ea.resolve({}, {})["verdict"] == "unknown")

print("RESULT %d / %d" % (passed, failed))
sys.exit(1 if failed else 0)
