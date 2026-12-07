# -*- coding: utf-8 -*-
"""问询台题库：按题材 + 分批（2026-12-07，S2 + S3）。

## 决策来源（作者问卷 `0-11-0-收尾拍板-20261206`）

- **D-306 / S2**：上限 200 题，下限 15 题，**推荐 50 题左右**。
- **D-307 / S3**：**B. 按题材动态生成**。

原来 `briefing.QUESTIONS` 是固定 15 条 —— 悬疑和奇幻拿到同一张卷，
而且永远 15 题，两条都落不了地。

## 判据（每条都能红）

1. **题量落在 [15, 200]**：每个题材都要满足 S2 的两端，且接近“推荐 50”。
2. **题材真的影响题面**：悬疑与奇幻的题号集合**不能相同**（否则等于没做 S3）；
   同一题材稳定（同输入同输出）。
3. **没命中题材不瞎猜**：`book.genre` 是空的或不认识 → 只给通用题，
   `genre_key` 为空，**不拿某个题材的题顶上**。
4. **通用骨架题一个字不改**：15 条原题的 id 必须全在（别的判据依赖它们）。
5. **每题都带 `accept`**：没有验收判据的题 = 问了白问。
6. **分批**：50 题不能一次糊上去；第一批必须**三层都有**（先让人看懂在问什么）；
   分批要能覆盖全部题**且不重不漏**。
7. **保存不吞题材答案**：答了题材题再保存，不能被判“未知题号”。

用法：python tests/unit/test_briefing_bank.py
"""
import io
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  → " + str(detail)[:220]) if detail else ""))


GENRES = ("奇幻", "科幻", "悬疑", "都市", "历史", "言情", "武侠", "恐怖")


def main():
    from utils import briefing as bf
    from utils import briefing_bank as bank

    print("=" * 66)
    print("  问询台题库：按题材（S3）+ 分批（S2）")
    print("=" * 66)

    print("\n【1】题量落在 S2 的两端，且接近“推荐 50”")
    rows = {}
    for g in GENRES + ("", "不存在的题材"):
        q = bf.questionnaire(g)
        rows[g or "(空)"] = q["total"]
        check("%s：题量 %d 在 [%d, %d]"
              % (g or "(空)", q["total"], bank.MIN_TOTAL, bank.MAX_TOTAL),
              15 <= q["total"] <= 200, q["total"])
    # 有题材时应当明显多于 15，且接近 50
    for g in GENRES:
        n = rows[g]
        check("%s：接近“推荐 50”（当前 %d）" % (g, n), n >= 40, n)

    print("\n【2】题材真的影响题面")
    s_mys = {q["id"] for q in bf.questionnaire("悬疑")["questions"]}
    s_fan = {q["id"] for q in bf.questionnaire("奇幻")["questions"]}
    check("悬疑与奇幻的题号集合不同（否则 S3 等于没做）", s_mys != s_fan,
          {"只在悬疑": sorted(s_mys - s_fan)[:3], "只在奇幻": sorted(s_fan - s_mys)[:3]})
    check("悬疑卷里有悬疑专项题", any(i.startswith("q_mys_") for i in s_mys),
          sorted(i for i in s_mys if i.startswith("q_mys_"))[:3])
    check("奇幻卷里有奇幻专项题", any(i.startswith("q_f_") for i in s_fan),
          sorted(i for i in s_fan if i.startswith("q_f_"))[:3])
    check("同一题材两次结果一致（确定性）",
          s_mys == {q["id"] for q in bf.questionnaire("悬疑")["questions"]})

    print("\n【3】没命中题材不瞎猜")
    q_empty = bf.questionnaire("")
    q_unknown = bf.questionnaire("外星种田")
    check("空题材：genre_key 为空", q_empty["genre_key"] == "", q_empty["genre_key"])
    check("空题材：genre_count=0（不拿某个题材顶上）",
          q_empty["genre_count"] == 0, q_empty["genre_count"])
    check("不认识的题材也不硬套", q_unknown["genre_key"] == "" and
          q_unknown["genre_count"] == 0, (q_unknown["genre_key"], q_unknown["genre_count"]))
    check("空题材仍有通用题（≥15）", q_empty["total"] >= 15, q_empty["total"])

    print("\n【4】通用骨架题一个字不改")
    ids_empty = {q["id"] for q in q_empty["questions"]}
    check("15 条骨架题全在",
          {q["id"] for q in bf.QUESTIONS} <= ids_empty,
          sorted({q["id"] for q in bf.QUESTIONS} - ids_empty))
    check("骨架题条数仍是 15", len(bf.QUESTIONS) == 15, len(bf.QUESTIONS))

    print("\n【5】每题都带 accept")
    for g in GENRES + ("",):
        q = bf.questionnaire(g)
        missing = [x["id"] for x in q["questions"]
                   if not str(x.get("accept") or "").strip()]
        if missing:
            check("%s：每题都带验收判据" % (g or "(空)"), False, missing[:4])
            break
    else:
        check("每个题材的每一题都带验收判据", True)

    print("\n【6】分批：不重不漏，第一批三层都有")
    q = bf.questionnaire("悬疑")
    allb = bank.batches(q["questions"], 12)
    flat = [x["id"] for b in allb for x in b]
    orig_ids = [x["id"] for x in q["questions"]]
    # ⚠️ 判据是**集合相等**，不是“逐位相同”：第一批本来就把三层打散，
    # 逐位比会把“按设计打散”判成 bug（第一版就这么假红过一次）。
    check("分批拼接后与题库**是同一组题**（不重不漏）",
          sorted(flat) == sorted(orig_ids),
          {"分批": len(flat), "原题": len(orig_ids),
           "只在分批": sorted(set(flat) - set(orig_ids))[:3],
           "只在原题": sorted(set(orig_ids) - set(flat))[:3]})
    check("没有重复题", len(flat) == len(set(flat)),
          [i for i in set(flat) if flat.count(i) > 1][:3])
    check("每批不超过 batch_size",
          all(len(b) <= 12 for b in allb), [len(b) for b in allb])
    first_layers = {x["layer"] for x in allb[0]}
    check("第一批三层都有（不是先答 12 道基调题）",
          len(first_layers) == 3, sorted(first_layers))
    check("分批数 > 1（50 题不该一次糊上去）", len(allb) > 1, len(allb))

    # 分页参数也要真的生效
    p0 = bf.questionnaire("悬疑", batch=0)
    p1 = bf.questionnaire("悬疑", batch=1)
    check("batch=0 与 batch=1 给出的题不同",
          [x["id"] for x in p0["page"]] != [x["id"] for x in p1["page"]], "")
    check("batch_index / batch_count 回传",
          p1["batch_index"] == 1 and p1["batch_count"] == len(allb),
          (p1["batch_index"], p1["batch_count"]))
    check("越界的 batch 被夹到范围内（不返回空页）",
          len(bf.questionnaire("悬疑", batch=99)["page"]) > 0, "")

    print("\n【7】保存不吞题材答案")
    import tempfile
    tmp = Path(tempfile.mkdtemp(prefix="nf_bank_"))
    try:
        spec = {"answers": {"q_tone": {"mode": "pick", "oid": 0},
                            "q_mys_fair": {"mode": "pick", "oid": 0}}}
        ok, msg = bf.save_spec(spec, tmp)
        check("答了题材题也能保存（不被判未知题号）", ok, msg)
        saved = bf.load_spec(tmp) or {}
        check("题材答案真的落盘",
              "q_mys_fair" in (saved.get("answers") or {}),
              sorted((saved.get("answers") or {})))
        # 规格书里也要显示出来，不能“存了但看不见”
        md = bf.spec_to_markdown(saved)
        check("规格书里能看到题材题的答案",
              "线索公平性" in md or "线索" in md, md[:120].replace("\n", " "))
        # 拼错的题号仍然要拦
        ok2, msg2 = bf.save_spec({"answers": {"q_没这题": {"mode": "pick", "oid": 0}}}, tmp)
        check("拼错的题号仍被拦（不是放开了不管）", not ok2, msg2)
    finally:
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n" + "=" * 60)
    print("  通过 %d / 失败 %d" % (len(PASS), len(FAIL)))
    for f in FAIL:
        print("    -", f)
    print("=" * 60)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
