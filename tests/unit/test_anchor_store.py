# -*- coding: utf-8 -*-
"""回归锚界面录入（P0-3 第六刀，2026-12-30）写口判据。

覆盖：
  1. normalize_anchors 校验：空 text / 坏 kind / 坏 scope / 缺章号 -> 错误且不写盘；
  2. save_anchors 写 data/canon/anchors.json，加载后可读、active=true；
  3. 第二次保存先备份旧版到 data/canon/history/；
  4. 坏条目拒收时旧文件不被覆盖；
  5. 中文别名（必须出现/不许出现、指定章）被规整成规范值；
  6. 写端点进 Agent 禁名单。
"""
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


def main():
    from utils import anchor_guard as ag
    from utils import agent_guard

    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        print("=== 1. 校验 ==")
        items, errs = ag.normalize_anchors([
            {"text": "", "kind": "must_not_exist", "scope": "book"},
            {"text": "x", "kind": "看不懂", "scope": "book"},
            {"text": "y", "kind": "must_not_exist", "scope": "哪里"},
            {"text": "z", "kind": "must_exist", "scope": "chapter"},
            "不是对象",
        ])
        check("坏条目都给错误（5 条）", len(errs) == 5, errs)
        check("没有返回坏条目", items == [], items)
        ok, msg, saved = ag.save_anchors(root, [{"text": "", "kind": "must_not_exist"}])
        check("坏条目 save 拒收", ok is False and "坏条目" in msg, msg)
        check("拒收时不写盘", not (root / "data" / "canon" / "anchors.json").exists())

        print("=== 2. 中文别名 + 自动 id + 落盘 ===")
        raw = [
            {"text": "后颈的监控术式", "kind": "不许出现", "scope": "全书", "note": "统一前颈"},
            {"text": "2026年5月", "kind": "必须出现", "scope": "指定章", "chapter": 2,
             "note": "时间锚"},
        ]
        items, errs = ag.normalize_anchors(raw)
        check("两条都规整成功", not errs and len(items) == 2, errs or items)
        check("别名转规范 kind/scope",
              items[0]["kind"] == "must_not_exist" and items[0]["scope"] == "book"
              and items[1]["kind"] == "must_exist" and items[1]["scope"] == "chapter"
              and items[1]["chapter"] == 2, items)
        check("自动分配不同 id", items[0]["id"] != items[1]["id"]
              and items[0]["id"].startswith("A"), [x["id"] for x in items])
        ok, msg, saved = ag.save_anchors(root, raw)
        check("save_anchors 成功", ok and len(saved) == 2, msg)
        p = root / "data" / "canon" / "anchors.json"
        check("anchors.json 真落盘", p.is_file())
        data = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
        check("落盘结构是 {version, anchors[]}",
              data.get("version") == 1 and len(data.get("anchors") or []) == 2, data)
        loaded = ag.load_anchors(root)
        check("load_anchors 回读 ok 且 2 条",
              loaded.get("ok") and len(loaded.get("anchors") or []) == 2, loaded.get("error"))
        check("active=true", ag.active(root) is True)

        print("=== 3. 覆盖前备份旧版 ===")
        ok2, msg2, saved2 = ag.save_anchors(root, [
            {"text": "旧毛病", "kind": "must_not_exist", "scope": "book"}])
        check("第二次保存成功", ok2, msg2)
        hists = sorted((root / "data" / "canon" / "history").glob("anchors_*.json"))
        check("旧版备份进 history", len(hists) >= 1, [x.name for x in hists])
        if hists:
            old = json.loads(hists[-1].read_text(encoding="utf-8"))
            check("备份的是上一版内容",
                  len(old.get("anchors") or []) == 2, old)

        print("=== 4. 坏条目拒收不改旧文件 ===")
        before = p.read_text(encoding="utf-8")
        ok3, msg3, _ = ag.save_anchors(root, [
            {"text": "好的", "kind": "must_not_exist"},
            {"text": "坏的", "kind": "不认识"},
        ])
        check("坏条目拒收", ok3 is False and "坏条目" in msg3, msg3)
        check("旧 anchors.json 一个字节没变",
              p.read_text(encoding="utf-8") == before)

    print("=== 5. 写端点进 Agent 禁名单 ===")
    check("/canon/anchors 在禁名单", "/canon/anchors" in agent_guard.FORBIDDEN_IN_AGENT_MODE)

    print()
    print("test_anchor_store: %d passed, %d failed" % (len(PASS), len(FAIL)))
    raise SystemExit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
