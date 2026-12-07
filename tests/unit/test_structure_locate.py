# -*- coding: utf-8 -*-
"""结构指标闭环：定位到段 + 改前改后对照（2026-12-07）。

## 要治的病

六项结构指标（J16–J21）原来只回答“这一章越线了 → 需人工抽样”，然后就没有下一步。
**报警不收尾 = 没有闭环**，这正是文本质量那条卡里排第 1 的短板。

## 判据（每条都能红）

1. **不适用不冒充**：无对白的散文体，四项对白指标必须是 `None`（N/A），不是 0 ——
   把“没有对白”报成“对话段占比 0%”是误报，会把散文一律标成需抽样。
2. **定位到段**：越线项必须能说出是**第几段**，且段号真指向那段（拿段号回查文本）。
3. **定位不猜结论**：定位结果里不许出现“该删 / 该改 / 建议删掉”这类判断词 ——
   那是创作决策，归作者。
4. **对照双向**：改前改后对照必须**同时**能报 improved 和 worse。
   反证：若只判“是否收敛”，把段落删到只剩一句也会让某些指标“变好”。
5. **数据不足要明说**：任一侧缺数据 → `unknown`，不猜。
6. **老口径能一键补齐**：15 条的旧口径表补成 22 条（J01–J22 含 J16–J21），
   产新版本、旧版进 history、**已有数值一个字不动**。

## 为什么第 6 条是必须的（真机实测）

作者工作区的 `data/judge/caliber.json` 只有 **15 条（J01–J15）**，
没有 J16–J21 → 六个结构指标**一项也判不了**，全返回“口径缺 J16”。
而界面上只有一句“先升级口径表”，**没有按钮** —— 等于这个面板对他完全无效，
他还不知道能修。

用法：python tests/unit/test_structure_locate.py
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
                           ("  → " + str(detail)[:220]) if detail else ""))


#: 有对白的稿：问号少、连续问答、长段
DIALOGUE = """他把箱子推上台阶。

“你找谁？”里面的人问。

“我找沈澜。”

“她不在。”

“那我等。”

“随你。”

他在门口坐了很久，看着雨丝斜斜地落下来，落在台阶上，落在铁皮箱子上，落在他袖口上。

门开了。

“进来吧。”

他站起来，把箱子拎起来，走了进去。
"""

#: 无对白的散文：四项对白指标必须 N/A
PROSE = """雾从港口爬上来，停在窗棂上。

窗台上那盆花枯了。他伸手碰了一下叶子，叶子碎了，碎得很轻。

港口那边有汽笛，一声，隔了很久又一声。
"""


def main():
    from utils.judge import structure as st
    from utils.judge.locate import compare, locate_chapter, summary, measure_text

    print("=" * 66)
    print("  结构指标闭环：定位到段 + 改前改后对照")
    print("=" * 66)

    # ---------------- 1. 不适用不冒充 ----------------
    print("\n【1】无对白的散文：四项对白指标必须是 N/A（不是 0）")
    m = measure_text(PROSE)
    na_codes = ("question_ratio", "single_turn_streak", "speaker_spread", "dialogue_cover")
    check("四项对白指标全是 None", all(m.get(c) is None for c in na_codes),
          {c: m.get(c) for c in na_codes})
    check("与对白无关的两项仍算得出来",
          m.get("aphorism_density") is not None and m.get("avg_para_len") is not None,
          {k: v for k, v in m.items() if k in ("aphorism_density", "avg_para_len")})

    # ---------------- 2/3. 定位到段 ----------------
    print("\n【2】定位到段：越线项要说出第几段，且段号真指向那段")
    md = measure_text(DIALOGUE)
    trig = [
        {"code": "avg_para_len", "label": "平均段长", "value": md["avg_para_len"],
         "limit": 5, "direction": "max", "hint": "段落太长"},
        {"code": "dialogue_cover", "label": "对话段占比", "value": md["dialogue_cover"],
         "limit": 0.95, "direction": "min", "hint": "对话太少"},
        {"code": "question_ratio", "label": "问号占对白", "value": md["question_ratio"],
         "limit": 0.5, "direction": "min", "hint": "对白全是陈述句"},
    ]
    loc = locate_chapter(DIALOGUE, trig)
    check("三项越线各有一条定位结果", len(loc) == 3, [r["code"] for r in loc])

    paras = DIALOGUE.split("\n\n")
    by_code = {r["code"]: r for r in loc}

    avg_items = by_code["avg_para_len"]["items"]
    check("平均段长：最长那段排第一，且是第 7 段",
          bool(avg_items) and avg_items[0]["para"] == 7, avg_items[:1])
    if avg_items:
        p = paras[avg_items[0]["para"] - 1]
        check("段号真指向那段（拿段号回查文本能命中摘录）",
              avg_items[0]["text"][:8] in p, (avg_items[0]["text"][:8], p[:20]))

    cover_items = by_code["dialogue_cover"]["items"]
    check("对话段占比：列出的都是**非对白段**",
          all("“" not in it["text"] for it in cover_items),
          [it["text"][:12] for it in cover_items[:2]])

    q_items = by_code["question_ratio"]["items"]
    check("问号占对白：列出的是陈述句而不是提问",
          bool(q_items) and all(not it["quote"].rstrip().endswith("？") for it in q_items),
          q_items[:2])
    check("陈述句带段号", all(it.get("para") for it in q_items), q_items[:2])

    print("\n【3】定位不猜结论（不许出现“该删/该改/建议”）")
    blob = json.dumps(loc, ensure_ascii=False)
    banned = [w for w in ("该删", "建议删", "该改", "应该删掉", "必须删")
              if w in blob]
    check("定位结果里没有创作判断词", not banned, banned)

    # ---------------- 4/5. 对照双向 ----------------
    print("\n【4】改前改后对照：必须能同时报 improved 与 worse")
    # 改后：把最长那段拆短（avg_para_len 变好），但对白段占比变差（因为加了叙述段）
    after = DIALOGUE.replace(
        "他在门口坐了很久，看着雨丝斜斜地落下来，落在台阶上，落在铁皮箱子上，落在他袖口上。",
        "他在门口坐了很久。\n\n雨丝落在台阶上。\n\n落在铁皮箱子上。\n\n落在他袖口上。")
    ma = measure_text(after)
    s = summary(md, ma)
    check("平均段长判为 improved",
          any(r["code"] == "avg_para_len" and r["verdict"] == "improved" for r in s["rows"]),
          [r for r in s["rows"] if r["code"] == "avg_para_len"])
    check("对话段占比判为 worse（加了叙述段）",
          any(r["code"] == "dialogue_cover" and r["verdict"] == "worse" for r in s["rows"]),
          [r for r in s["rows"] if r["code"] == "dialogue_cover"])
    check("结论里同时提到“改好”和“变差”",
          "改好" in s["text"] and "变差" in s["text"], s["text"])

    print("\n【5】数据不足 → unknown，不猜")
    half = {"question_ratio": 0.1, "single_turn_streak": None,
            "speaker_spread": None, "aphorism_density": 0.02,
            "dialogue_cover": 0.3, "avg_para_len": 40.0}
    rows = compare(md, half)
    check("缺数据那几项判 unknown",
          all(r["verdict"] == "unknown" for r in rows
              if r["before"] is None or r["after"] is None),
          [r["code"] for r in rows if r["verdict"] == "unknown"])
    check("两侧都有数的那项正常判断",
          any(r["verdict"] in ("improved", "worse", "same") for r in rows),
          [r["code"] for r in rows if r["verdict"] in ("improved", "worse", "same")])

    # ---------------- 6. 老口径一键补齐 ----------------
    print("\n【6】15 条的旧口径表能补齐到含 J16–J21（已有数值不动）")
    from utils.judge import caliber as cal
    tmp = Path(tempfile.mkdtemp(prefix="nf_cal_"))
    try:
        (tmp / "data" / "judge").mkdir(parents=True)
        # 造一份“老检查标准”：只有 J01–J15，且 J01 的值被作者改成 7000（不许被冲掉）
        old = {"version": 3, "fingerprint": "x", "updated_at": "2026-11-30T00:00:00",
               "updated_by": "作者", "calibrated": False,
               "criteria": [dict(c) for c in cal.FACTORY if c["id"] <= "J15"]}
        for c in old["criteria"]:
            if c["id"] == "J01":
                c["value"] = 7000
        (tmp / "data" / "judge" / "caliber.json").write_text(
            json.dumps(old, ensure_ascii=False, indent=2), encoding="utf-8")

        doc = cal.load(tmp)
        before_ids = [c["id"] for c in doc["criteria"]]
        check("升级前确实没有 J16–J21",
              not any(i in before_ids for i in
                      ("J16", "J17", "J18", "J19", "J20", "J21")), before_ids[-4:])

        ok, res = cal.upgrade(tmp, by="测试补齐")
        check("upgrade 返回 ok", ok and res.get("ok"), str(res)[:120])
        check("changed=True", bool(res.get("changed")), res.get("changed"))
        check("补上了 J16–J21",
              all(i in (res.get("added") or []) for i in
                  ("J16", "J17", "J18", "J19", "J20", "J21")), res.get("added"))

        doc2 = cal.load(tmp)
        ids2 = [c["id"] for c in doc2["criteria"]]
        check("口径表里现在有 J16–J21",
              all(i in ids2 for i in ("J16", "J17", "J18", "J19", "J20", "J21")), len(ids2))
        j01 = next(c for c in doc2["criteria"] if c["id"] == "J01")
        check("**作者改过的 J01=7000 一个字没动**", j01.get("value") == 7000, j01.get("value"))
        check("版本号涨了", doc2.get("version") == 4, doc2.get("version"))
        check("旧版进了 history", len(doc2.get("history") or []) == 1,
              len(doc2.get("history") or []))

        # 幂等：再跑一次不该再变
        ok2, res2 = cal.upgrade(tmp, by="再补一次")
        check("已是最新时不重复写盘", ok2 and res2.get("changed") is False, res2.get("changed"))

        # 升级后六项真能判了
        vals = cal.values(doc2)
        missing = [c for c in ("J16", "J17", "J18", "J19", "J20", "J21") if c not in vals]
        check("升级后六项阈值都在 values() 里", not missing, missing)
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
