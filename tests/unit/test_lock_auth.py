# -*- coding: utf-8 -*-
"""锁定句授权账（P0-3 第四刀，2026-12-30）判据。

覆盖：
  1. authorize 缺 evidence / arbiter / authorized_by -> 拒收且不写盘；
  2. locked_quote 不是第 N 章当前锁定句 -> 拒收；
  3. 合法授权落账（可列、可读）；
  4. apply 命中锁定句：无 auth / 无效 auth -> denied_locked；有效 auth -> 放行并标记 used；
  5. 同一 auth 再用被拒；revert 该动作后 auth 恢复 authorized；
  6. 写端点进 Agent 禁名单；只读 GET 不拦。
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


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def make_root(td, text):
    r = Path(td)
    write(r / "data" / "chapters" / "refined" / "01.md", text)
    write(r / "data" / "canon" / "cards" / "01.json", json.dumps(
        {"time_anchor": "第1章", "locked_quotes": ["作者原句"]}, ensure_ascii=False))
    return r


def main():
    from utils import anchor_actions as aa
    from utils import lock_auth as la
    from utils import agent_guard

    text = "## 第1章\n\n作者原句不可改。别的句子。\n"
    quote = "作者原句"
    new_text = "这句已改。"
    ph = aa.paragraph_hash(aa.paragraph_of_quote(text, quote))

    with tempfile.TemporaryDirectory() as td:
        root = make_root(td, text)
        print("=== 1. authorize 三要素校验 ===")
        ok, err = la.authorize(root, 1, quote, "", "设定集", "作者")
        check("缺 evidence 拒收", ok is False and "evidence" in str(err), err)
        ok, err = la.authorize(root, 1, quote, "第十二章原文", "", "作者")
        check("缺 arbiter 拒收", ok is False and "arbiter" in str(err), err)
        ok, err = la.authorize(root, 1, quote, "第十二章原文", "设定集", "")
        check("缺 authorized_by 拒收", ok is False and "authorized_by" in str(err), err)
        check("拒收不写盘", not (root / "data" / "canon" / "lock_authorizations.json").exists())
        ok, err = la.authorize(root, 1, "不存在的句子", "证据", "设定集", "作者")
        check("不是当前锁定句拒收", ok is False and "不是第1章当前的锁定原句" in str(err), err)

        print("=== 2. 合法授权落账 ===")
        ok, item = la.authorize(root, 1, quote, "第十二章原文证据", "已发表正文 > 设定",
                                "作者", reason="作者点头改这一句")
        check("authorize 成功", ok and item.get("status") == "authorized", item)
        check("授权账落盘", (root / "data" / "canon" / "lock_authorizations.json").is_file())
        ok, items, err = la.list_authorizations(root, 1)
        check("list_authorizations 可列", ok and len(items) == 1, items)

        print("=== 3. apply 锁定句：无/错授权拒绝，有效授权放行 ===")
        ok, rec = aa.apply(root, 1, quote, ph, new_text, "无授权")
        check("无 auth_id -> denied_locked",
              ok is False and rec.get("status") == "denied_locked", rec.get("status"))
        ok, rec = aa.apply(root, 1, quote, ph, new_text, "错授权", auth_id="la-not-exist")
        check("无效 auth_id -> denied_locked",
              ok is False and rec.get("status") == "denied_locked", rec.get("status"))
        ok, rec = aa.apply(root, 1, quote, ph, new_text, "有授权",
                           auth_id=item["id"])
        check("有效授权 -> apply 成功", ok and rec.get("status") == "applied", rec.get("status"))
        check("回执带 auth_id", rec.get("auth_id") == item["id"], rec.get("auth_id"))
        ok, items, err = la.list_authorizations(root, 1)
        it2 = items[0]
        check("授权标记 used", it2.get("status") == "used", it2.get("status"))
        check("授权记录 used_by_action", it2.get("used_by_action") == rec["id"],
              (it2.get("used_by_action"), rec.get("id")))
        okc, errc = la.check_authorization(root, item["id"], 1, quote, new_text)
        check("已用授权不能再通过 check", okc is False and "不是可用状态" in str(errc), errc)
        got = (root / "data" / "chapters" / "refined" / "01.md").read_text(encoding="utf-8")
        check("正文已改成新文本且不再含锁定句",
              new_text in got and quote not in got and "别的句子。" in got, repr(got))

        print("=== 4. 回退恢复授权 ===")
        okr, rr = aa.revert(root, rec["id"])
        check("revert 成功", okr, rr)
        check("正文回退到原锁定句",
              quote in (root / "data" / "chapters" / "refined" / "01.md").read_text(encoding="utf-8"))
        ok, items, err = la.list_authorizations(root, 1)
        it3 = items[0]
        check("回退后授权恢复 authorized",
              it3.get("status") == "authorized" and it3.get("used_by_action") == "", it3)
        ok, item2 = la.authorize(root, 1, quote, "新证据", "裁判", "作者")
        check("再登记一条新授权成功", ok, item2)
        ok, rec2 = aa.apply(root, 1, quote, ph, new_text, "再改", auth_id=it3["id"])
        check("恢复后的授权可再次使用", ok and rec2.get("status") == "applied", rec2.get("status"))

    print("=== 5. 写端点进 Agent 禁名单 ===")
    check("authorize 禁", "/canon/lock/authorize" in agent_guard.FORBIDDEN_IN_AGENT_MODE)
    check("只读 GET 不拦",
          "/canon/lock/authorizations" not in agent_guard.FORBIDDEN_IN_AGENT_MODE)

    print()
    print("test_lock_auth: %d passed, %d failed" % (len(PASS), len(FAIL)))
    raise SystemExit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
