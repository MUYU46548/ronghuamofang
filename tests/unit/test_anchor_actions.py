# -*- coding: utf-8 -*-
"""锚点动作 + 回退（P0-3 第三刀，2026-12-30）判据。

覆盖：
  1. quote+para_hash 命中 -> 原子替换，只动目标 quote，回执 + before 备份落地；
  2. para_hash 不符 / quote 找不到 / quote 不唯一 -> 拒绝并留回执，正文不动；
  3. 命中 locked_quotes 且无授权 -> denied_locked 留档，正文 hash 不变；
  4. 替换后新增回归锚 issue -> denied_anchor_regression，正文不动；
  5. 单条回退：回退后 sha256 == before 备份；已有后续动作时拒绝回退旧动作；
  6. 批次 / 轮次回退（倒序）回到最初文本；
  7. `agent_guard.FORBIDDEN_IN_AGENT_MODE` 含 apply/revert 写端点（只读 GET 不拦）。
"""
import hashlib
import io
import json
import sys
import tempfile
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  → " + str(detail)[:240]) if detail else ""))


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def make_root(td, text):
    r = Path(td)
    write(r / "data" / "chapters" / "refined" / "01.md", text)
    return r


def main():
    from utils import anchor_actions as aa
    from utils import agent_guard

    print("=== 1. 命中 quote+para_hash -> 原子替换 ===")
    with tempfile.TemporaryDirectory() as td:
        text = "## 第1章\n\n旧句甲。旧句乙。\n"
        root = make_root(td, text)
        quote = "旧句甲。"
        ph = aa.paragraph_hash(aa.paragraph_of_quote(text, quote))
        ok, rec = aa.apply(root, 1, quote, ph, "新句甲。", "把甲句改顺")
        check("apply 成功", ok and rec.get("status") == "applied", rec)
        after = (root / "data" / "chapters" / "refined" / "01.md").read_text(encoding="utf-8")
        check("只改目标 quote（其余逐字符不变）",
              after == "## 第1章\n\n新句甲。旧句乙。\n", repr(after))
        check("回执写盘", (root / "data" / "canon" / "actions" / (rec["id"] + ".json")).is_file())
        check("before 备份写盘", (root / "data" / "canon" / "actions" / (rec["id"] + ".before.md")).is_file())
        check("回执 after_sha 匹配当前正文", rec["after_sha"] == sha(after))
        check("回执 before_sha 匹配备份",
              rec["before_sha"] == sha((root / "data" / "canon" / "actions" / (rec["id"] + ".before.md")).read_text(encoding="utf-8")))

        print("=== 2. 校验失败拒绝（hash / quote 缺失 / 不唯一） ===")
        ok2, r2 = aa.apply(root, 1, "旧句乙。", "0" * 64, "新乙。", "试试")
        check("para_hash 不符 -> 拒绝并留回执",
              ok2 is False and r2.get("status") == "rejected_hash_mismatch",
              r2.get("status"))
        check("被拒后正文不变",
              (root / "data" / "chapters" / "refined" / "01.md").read_text(encoding="utf-8")
              == "## 第1章\n\n新句甲。旧句乙。\n")
        ok3, r3 = aa.apply(root, 1, "不存在的句子。",
                           aa.paragraph_hash("x"), "x", "试试")
        check("quote 找不到 -> 拒绝并留回执",
              ok3 is False and r3.get("status") == "rejected_not_found", r3.get("status"))
        write(root / "data" / "chapters" / "refined" / "01.md",
              "## 第1章\n\n重复句。重复句。\n")
        ok4, r4 = aa.apply(root, 1, "重复句。",
                           aa.paragraph_hash("重复句。重复句。"), "改。", "试试")
        check("quote 不唯一 -> 拒绝并留回执",
              ok4 is False and r4.get("status") == "rejected_ambiguous", r4.get("status"))

    print("=== 3. 锁定句无授权 -> 拦截并留档 ===")
    with tempfile.TemporaryDirectory() as td:
        text = "## 第1章\n\n作者原句不可改。别的句子。\n"
        root = make_root(td, text)
        write(root / "data" / "canon" / "cards" / "01.json", json.dumps(
            {"time_anchor": "第1章", "locked_quotes": ["作者原句"]},
            ensure_ascii=False))
        before = sha(text)
        ok, rec = aa.apply(root, 1, "作者原句", aa.paragraph_hash(
            aa.paragraph_of_quote(text, "作者原句")), "被改掉的原句", "试试")
        check("命中锁定句 -> denied_locked", ok is False and rec.get("status") == "denied_locked",
              rec)
        check("denied 回执落地",
              (root / "data" / "canon" / "actions" / (rec["id"] + ".json")).is_file())
        check("正文 hash 未变",
              sha((root / "data" / "chapters" / "refined" / "01.md").read_text(encoding="utf-8"))
              == before)

    print("=== 4. 替换后新增回归锚 -> 拒绝 ===")
    with tempfile.TemporaryDirectory() as td:
        text = "## 第1章\n\n正常句。旧句。\n"
        root = make_root(td, text)
        write(root / "data" / "canon" / "anchors.json", json.dumps(
            {"anchors": [{"text": "禁词", "kind": "must_not_exist", "scope": "book"}]},
            ensure_ascii=False))
        ok, rec = aa.apply(root, 1, "正常句。", aa.paragraph_hash(
            aa.paragraph_of_quote(text, "正常句。")), "这里出现禁词。", "会引入回归")
        check("新增回归锚 -> denied_anchor_regression",
              ok is False and rec.get("status") == "denied_anchor_regression", rec)
        check("拒绝后正文不变",
              (root / "data" / "chapters" / "refined" / "01.md").read_text(encoding="utf-8") == text)

    print("=== 5. 单条回退 + 后续动作保护 ===")
    with tempfile.TemporaryDirectory() as td:
        text = "## 第1章\n\n甲句。乙句。\n"
        root = make_root(td, text)
        ph = aa.paragraph_hash(aa.paragraph_of_quote(text, "甲句。"))
        ok1, rec1 = aa.apply(root, 1, "甲句。", ph, "新甲。", "一", round_id="R1")
        check("第一动作成功", ok1, rec1)
        text2 = (root / "data" / "chapters" / "refined" / "01.md").read_text(encoding="utf-8")
        ph2 = aa.paragraph_hash(aa.paragraph_of_quote(text2, "乙句。"))
        ok2, rec2 = aa.apply(root, 1, "乙句。", ph2, "新乙。", "二", round_id="R1")
        check("第二动作成功", ok2, rec2)
        # 先回退旧动作应被拒（当前正文已是第二个动作之后）
        okr, rr = aa.revert(root, rec1["id"])
        check("有后续动作时拒绝回退旧动作", okr is False and "后面还有动作" in rr.get("error", ""), rr)
        # 单条回退最新动作
        okr2, rr2 = aa.revert(root, rec2["id"])
        check("单条回退最新动作成功", okr2, rr2)
        after_rev = (root / "data" / "chapters" / "refined" / "01.md").read_text(encoding="utf-8")
        check("回退后文本 == 该动作 before 备份",
              sha(after_rev) == rec2["before_sha"], (after_rev, rec2["before_sha"]))
        # 再回退第一条（轮回初始）
        okr3, rr3 = aa.revert(root, rec1["id"])
        check("再回退第一条成功", okr3, rr3)
        final = (root / "data" / "chapters" / "refined" / "01.md").read_text(encoding="utf-8")
        check("两条回退后 == 最初文本", final == text, repr(final))
        check("重复回退被拒", aa.revert(root, rec1["id"])[0] is False)

    print("=== 6. 轮次 / 批次回退 ===")
    with tempfile.TemporaryDirectory() as td:
        text = "## 第1章\n\n甲句。乙句。\n"
        root = make_root(td, text)
        ph = aa.paragraph_hash(aa.paragraph_of_quote(text, "甲句。"))
        ok1, rec1 = aa.apply(root, 1, "甲句。", ph, "新甲。", "一", round_id="R9")
        t2 = (root / "data" / "chapters" / "refined" / "01.md").read_text(encoding="utf-8")
        ok2, rec2 = aa.apply(root, 1, "乙句。", aa.paragraph_hash(
            aa.paragraph_of_quote(t2, "乙句。")), "新乙。", "二", round_id="R9")
        check("轮次内两动作成功", ok1 and ok2, (rec1.get("id"), rec2.get("id")))
        okr, rr = aa.revert_round(root, "R9")
        check("revert_round 成功并倒序回退", okr, rr)
        final = (root / "data" / "chapters" / "refined" / "01.md").read_text(encoding="utf-8")
        check("轮次回退后 == 最初文本", final == text, repr(final))
        check("列回执（含 reverted 状态）",
              {x.get("status") for x in aa.list_actions(root, 1)} == {"reverted"},
              [x.get("status") for x in aa.list_actions(root, 1)])

    print("=== 7. 写端点进 Agent 禁名单 ===")
    check("apply 禁", "/canon/anchor/apply" in agent_guard.FORBIDDEN_IN_AGENT_MODE)
    check("revert 禁", "/canon/anchor/revert" in agent_guard.FORBIDDEN_IN_AGENT_MODE)
    check("只读 actions 不拦", "/canon/anchor/actions" not in agent_guard.FORBIDDEN_IN_AGENT_MODE)

    print()
    print("test_anchor_actions: %d passed, %d failed" % (len(PASS), len(FAIL)))
    raise SystemExit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
