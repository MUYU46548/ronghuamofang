# -*- coding: utf-8 -*-
"""书名/题材/章数可改（2026-12-06）。

作者原话：“书名都不是那么容易能定下来的（别告诉我现在连书名都是一次性写死根本改不了）。”

实测：`set_book_fields` 支持 name/genre/chapters，但**没有任何端点/界面调它** ——
等于一次写死；跳过首启向导时那句“可在设置 → 项目里补填”也是假的。

本用例守四件：
1. GET 读得到当前 book 块；
2. POST 改得动（保留注释、写后回读一致）；
3. 非法值 400（空书名 / 章数越界 / 未知字段）；
4. 改名不影响 project.yaml 里其它注释。

用法：python tests/unit/test_book_fields.py
"""
import io
import sys
import tempfile
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  → " + str(detail)[:200]) if detail else ""))


class _H:
    def __init__(self):
        pass


def main():
    import nf_api as api_mod
    from nf_api_domains import book_fields as dom

    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        (root / "config").mkdir(parents=True)
        (root / "config" / "project.yaml").write_text(
            "# 顶部注释要保住\nbook:\n  name: \"示例书名（待填写）\"\n  genre: \"\"\n"
            "  chapters: 40\n  target_words: 300000\n", encoding="utf-8")
        old = api_mod.ROOT
        try:
            api_mod.ROOT = root
            rc, p = dom.handle_book_fields_get(_H())
            check("GET 返回 200", rc == 200 and p["ok"] is True, rc)
            check("读到当前书名", p["current"]["name"] == "示例书名（待填写）",
                  p["current"]["name"])

            rc2, p2 = dom.handle_book_fields_set(
                _H(), {"name": "雾港纪", "genre": "悬疑", "chapters": 12})
            check("POST 改名成功", rc2 == 200 and p2["ok"] is True, (rc2, str(p2)[:120]))
            text = (root / "config" / "project.yaml").read_text(encoding="utf-8")
            check("文件里是新书名", "雾港纪" in text)
            check("顶部注释没丢", "顶部注释要保住" in text)

            rc3, p3 = dom.handle_book_fields_get(_H())
            check("回读一致（写→读真链路）",
                  p3["current"]["name"] == "雾港纪" and int(p3["current"]["chapters"]) == 12,
                  p3["current"])

            rc4, _p4 = dom.handle_book_fields_set(_H(), {"name": "   "})
            check("空书名 400", rc4 == 400, rc4)
            rc5, _p5 = dom.handle_book_fields_set(_H(), {"chapters": 5000})
            check("章数越界 400", rc5 == 400, rc5)
            rc6, _p6 = dom.handle_book_fields_set(_H(), {"乱写": 1})
            check("未知字段 400", rc6 == 400, rc6)

            # 改名之后再改名（避免“一次写死”这件事复发）
            rc7, p7 = dom.handle_book_fields_set(_H(), {"name": "雾港纪·上部"})
            check("可以改第二次", rc7 == 200 and p7["current"]["name"] == "雾港纪·上部",
                  p7["current"]["name"])

            # 占位名不是书名（2026-12-07 事故：书名真叫 `示例书名（待填写）` 整个项目废掉）
            for bad in ("示例书名（待填写）", "待定书名", "我的书（待填写）"):
                rcb, pb = dom.handle_book_fields_set(_H(), {"name": bad})
                check("占位名 400：%s" % bad, rcb == 400 and not pb.get("ok"),
                      (rcb, str(pb)[:120]))
            after = dom.handle_book_fields_get(_H())[1]["current"]["name"]
            check("被拒后盘上书名没被改坏", after == "雾港纪·上部", after)
        finally:
            api_mod.ROOT = old

    print("\n%d 通过 / %d 失败" % (len(PASS), len(FAIL)))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
