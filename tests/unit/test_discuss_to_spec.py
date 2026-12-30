# -*- coding: utf-8 -*-
"""`utils/discuss_to_spec` 判据：讨论定稿 → 规格书 brain 的合并。

用真盘（临时目录），不 mock 文件系统 —— 本模块全部是文件读写，
mock 掉就等于只测了自己的假设。

    python tests/unit/test_discuss_to_spec.py
"""
from __future__ import annotations

import io
import json
import shutil
import sys
import tempfile
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from utils import discuss_to_spec as d2s                        # noqa: E402
from utils import briefing as bf                                 # noqa: E402

OK, BAD = 0, 0
FAILS = []


def check(name, cond, detail=None):
    global OK, BAD
    if cond:
        OK += 1
        print(f"  [PASS] {name}")
    else:
        BAD += 1
        FAILS.append(name)
        print(f"  [FAIL] {name}" + (f"  -> {detail}" if detail is not None else ""))


def mkroot():
    d = Path(tempfile.mkdtemp(prefix="nf_d2s_"))
    (d / "data" / "spec").mkdir(parents=True)
    (d / "data" / "discuss" / "book").mkdir(parents=True)
    return d


def write_spec(root, spec):
    p = root / "data" / "spec" / "spec.json"
    p.write_text(json.dumps(spec, ensure_ascii=False, indent=1), encoding="utf-8")


def read_spec(root):
    return json.loads((root / "data" / "spec" / "spec.json").read_text(encoding="utf-8"))


def write_thread(root, topic, status="decided", **kw):
    st = {"chapter": "book", "topic": topic, "status": status}
    st.update(kw)
    p = root / "data" / "discuss" / "book" / (topic + ".json")
    p.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
    return p


BASE_SPEC = {
    "brain": {"premise": "", "genre": "历史", "audience": "",
              "rules": [], "taboos": [], "voice": [], "plant": [], "payoff": []},
    "characters": [], "relations": [], "answers": {},
}


def main():
    print("=" * 68)
    print("  讨论定稿 → 规格书（discuss_to_spec）")
    print("=" * 68)

    # ---------------------------------------------------------------- D1 无规格书
    print("\n[D1] 没有规格书时：从定稿讨论**生成**一份（不是拒绝）")
    root = mkroot()
    try:
        write_thread(root, "写什么", status="decided",
                     summary="一个关于等待的故事",
                     constraints={"must": ["每章推进一件事"]})
        ok, msg, stats = d2s.merge_into_spec(root=str(root))
        # 2026-12-02 改：原来这里拒绝并提示"先去问询台答题"——但用户刚在讨论里定稿，
        # 再被指回去答题是循环指路，整条链断在这。讨论稿本身就是内容。
        check("D1 无 spec.json 时能从讨论生成", ok is True, (ok, msg[:80]))
        check("D1 stats 标明是新建", stats.get("created") is True, stats)
        sp_path = root / "data" / "spec" / "spec.json"
        check("D1 spec.json 真的写出来了", sp_path.is_file())
        if sp_path.is_file():
            sp = json.loads(sp_path.read_text(encoding="utf-8"))
            check("D1 brain.premise 来自讨论",
                  sp["brain"].get("premise") == "一个关于等待的故事",
                  sp["brain"].get("premise"))
            check("D1 记下来源是讨论",
                  (sp.get("_meta") or {}).get("created_from") == "discuss",
                  sp.get("_meta"))
    finally:
        shutil.rmtree(root, ignore_errors=True)

    # ---------------------------------------------------------------- D1b 无定稿
    print("\n[D1b] 一条定稿都没有时：仍然拒绝（不造空壳）")
    root = mkroot()
    try:
        ok, msg, stats = d2s.merge_into_spec(root=str(root))
        check("D1b 无定稿 → 失败", ok is False, (ok, msg[:60]))
        check("D1b 没有偷偷创建 spec.json",
              not (root / "data" / "spec" / "spec.json").exists())
    finally:
        shutil.rmtree(root, ignore_errors=True)

    # ---------------------------------------------------------------- D2 无定稿
    print("\n[D2] 只有未定稿的讨论 → 拒绝并如实说")
    root = mkroot()
    try:
        write_spec(root, BASE_SPEC)
        write_thread(root, "还在聊", status="open", summary="没定呢")
        ok, msg, stats = d2s.merge_into_spec(root=str(root))
        check("D2 无定稿 → 失败", ok is False, (ok, msg[:60]))
        check("D2 提到要定稿", "定稿" in msg, msg[:80])
        check("D2 pending 计数为 1", stats.get("pending") == 1, stats)
        check("D2 spec 没被改动",
              read_spec(root)["brain"].get("premise") == "", read_spec(root)["brain"])
    finally:
        shutil.rmtree(root, ignore_errors=True)

    # ---------------------------------------------------------------- D3 正常合并
    print("\n[D3] 定稿讨论合并进 brain")
    root = mkroot()
    try:
        write_spec(root, json.loads(json.dumps(BASE_SPEC)))
        write_thread(
            root, "这本书写什么", status="decided",
            summary="一个关于等待与失约的故事",
            constraints={
                "must": ["每章至少推进一件具体的事", "主角必须付出代价"],
                "must_not": ["不写超自然设定", "不出现现代网络用语"],
                "voice": ["短句为主，少形容词"],
                "foreshadow_plant": ["雨夜那把伞"],
                "foreshadow_payoff": ["第 20 章回收伞的来历"],
                "authority": ["已发表正文优先于设定词条与旧稿"],
            },
            decided_at="2026-12-02T10:00:00",
        )
        ok, msg, stats = d2s.merge_into_spec(root=str(root))
        check("D3 合并成功", ok is True, (ok, msg[:80]))
        sp = read_spec(root)
        brain = sp["brain"]
        check("D3 premise 写入", brain.get("premise") == "一个关于等待与失约的故事",
              brain.get("premise"))
        check("D3 rules 两条都在", len(brain.get("rules") or []) == 2,
              brain.get("rules"))
        check("D3 rules 带来源标记",
              all("写作讨论：这本书写什么" in str(x) for x in brain["rules"]),
              brain["rules"])
        check("D3 taboos 两条", len(brain.get("taboos") or []) == 2, brain.get("taboos"))
        check("D3 voice 一条", len(brain.get("voice") or []) == 1, brain.get("voice"))
        check("D3 plant/payoff 各一条",
              len(brain.get("plant") or []) == 1 and len(brain.get("payoff") or []) == 1,
              (brain.get("plant"), brain.get("payoff")))
        check("D3 authority（裁判源）一条",
              len(brain.get("authority") or []) == 1, brain.get("authority"))
        check("D3 已有的 genre 一个字没动", brain.get("genre") == "历史", brain.get("genre"))
        check("D3 记录合并时间", bool(sp["_meta"].get("discuss_merged_at")),
              sp.get("_meta"))
        check("D3 stats 报出新增数", stats.get("merged", 0) >= 6, stats)

        # ------------------------------------------------------------ D4 幂等
        print("\n[D4] 重复合并必须幂等（不重复追加）")
        before = json.loads(json.dumps(read_spec(root)["brain"]))
        ok2, msg2, stats2 = d2s.merge_into_spec(root=str(root))
        after = read_spec(root)["brain"]
        check("D4 二次合并成功", ok2 is True, msg2[:60])
        check("D4 rules 数量不变", len(after["rules"]) == len(before["rules"]),
              (len(before["rules"]), len(after["rules"])))
        check("D4 全部计入 kept（没有新增）", stats2.get("merged") == 0, stats2)
    finally:
        shutil.rmtree(root, ignore_errors=True)

    # ---------------------------------------------------------------- D5 不覆盖
    print("\n[D5] 规格书已有内容时：保留原值 + 记冲突（不静默覆盖）")
    root = mkroot()
    try:
        spec = json.loads(json.dumps(BASE_SPEC))
        spec["brain"]["premise"] = "用户手填的内核，绝不能被我覆盖"
        write_spec(root, spec)
        write_thread(root, "新讨论", status="decided",
                     summary="讨论给出的另一个内核",
                     constraints={"must": ["做到某件事"]})
        ok, msg, stats = d2s.merge_into_spec(root=str(root))
        check("D5 合并仍成功（不是整单失败）", ok is True, msg[:60])
        sp = read_spec(root)
        check("D5 premise 保留用户原值",
              sp["brain"]["premise"] == "用户手填的内核，绝不能被我覆盖",
              sp["brain"]["premise"])
        check("D5 冲突被记录", stats.get("conflicts", 0) == 1, stats)
        cd = (stats.get("conflict_detail") or [])
        check("D5 冲突明细带双方内容",
              bool(cd) and "kept" in cd[0] and "from_discuss" in cd[0], cd)
        check("D5 列表字段仍然追加进去了（不受标量冲突影响）",
              len(sp["brain"]["rules"]) == 1, sp["brain"]["rules"])
    finally:
        shutil.rmtree(root, ignore_errors=True)

    # ---------------------------------------------------------------- D6 章级不混入
    print("\n[D6] 章级讨论不得混进整本书规格书")
    root = mkroot()
    try:
        write_spec(root, json.loads(json.dumps(BASE_SPEC)))
        # 章级讨论放 data/discuss/03/，不该被读
        d3 = root / "data" / "discuss" / "03"
        d3.mkdir(parents=True)
        (d3 / "第三章讨论.json").write_text(json.dumps({
            "chapter": 3, "topic": "第三章讨论", "status": "decided",
            "summary": "这是某一章的结论", "constraints": {"must": ["本章要素"]},
        }, ensure_ascii=False), encoding="utf-8")
        # 书级只放一条未定稿的，于是"无定稿"应当失败
        write_thread(root, "书级还没定", status="open")
        ok, msg, stats = d2s.merge_into_spec(root=str(root))
        check("D6 章级已定稿也不算数（只读书级）", ok is False, (ok, msg[:60]))
        check("D6 规格书没被章级内容污染",
              read_spec(root)["brain"]["premise"] == "",
              read_spec(root)["brain"]["premise"])
    finally:
        shutil.rmtree(root, ignore_errors=True)

    # ---------------------------------------------------------------- D7 真 apply
    print("\n[D7] 合并后的 spec 能真的被 briefing.apply 消费")
    root = mkroot()
    try:
        write_spec(root, json.loads(json.dumps(BASE_SPEC)))
        write_thread(root, "内核", status="decided",
                     summary="一个人回到故乡却发现家没了",
                     constraints={"must": ["开篇三章内交代离乡原因"]})
        ok, msg, _ = d2s.merge_into_spec(root=str(root))
        check("D7 合并成功", ok is True, msg[:60])
        ok2, msg2, stats2 = bf.apply_to_setting(root=str(root))
        check("D7 apply 到 setting.json 成功", ok2 is True, msg2[:80])
        sp = root / "data" / "setting" / "setting.json"
        check("D7 setting.json 真的生成了", sp.is_file())
        if sp.is_file():
            setting = json.loads(sp.read_text(encoding="utf-8"))
            chars = setting.get("characters") or []
            check("D7 characters 非空（满足 stage1 校验）", len(chars) >= 1, len(chars))
    finally:
        shutil.rmtree(root, ignore_errors=True)

    print("\n" + "=" * 68)
    print("  通过 %d / 失败 %d" % (OK, BAD))
    for f in FAILS:
        print("   x " + f)
    print("=" * 68)
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
