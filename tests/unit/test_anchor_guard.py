# -*- coding: utf-8 -*-
"""回归锚 + 作者原句锁定（P0-3 第一刀，2026-12-30）。

锁：
1. 未配置（无 anchors.json、无 locked_quotes）→ active=False，不拦旧工作区，明说“未生效（不是通过）”；
2. anchors 解析：anchors 数组 + 顶层 must_exist/must_not_exist；中文别名；坏 JSON/坏条目不当作通过；
3. 回归锚：must_not_exist 出现 = 复现、must_exist 缺失 = 丢失；book 作用域全书汇总、
   chapter 作用域只查该章；check_chapter 不判 book must_exist（由 check_book 汇总）；
4. 作者原句锁定：locked_quotes 缺失 → locked_quote_missing；inherit: true 继承原句；
   标点走 text_norm、空白忽略；坏 locked_quotes 不当作通过；
5. 章正文层：refined > checked > raw；缺正文不当作通过；
6. 导出链（stage7）与 nfctl anchors 共用这一把尺（集成在 test_export_chain + 这里验 CLI）。

用法：python tests/unit/test_anchor_guard.py
"""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from utils import anchor_guard as ag                    # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  -> " + str(detail)[:240]) if detail else ""))


def _json(p, obj):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


def make_root(chapters=None, anchors=None, cards=None, layers=None):
    """chapters: {n: text} → refined 层；layers: {(layer, n): text}；anchors: dict|str；cards: {n: dict|str}。"""
    tmp = Path(tempfile.mkdtemp(prefix="nf_anchor_guard_"))
    for n, text in (chapters or {}).items():
        p = tmp / "data" / "chapters" / "refined" / ("%02d.md" % n)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    for (layer, n), text in (layers or {}).items():
        p = tmp / "data" / "chapters" / layer / ("%02d.md" % n)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    if anchors is not None:
        p = tmp / "data" / "canon" / "anchors.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(anchors, str):
            p.write_text(anchors, encoding="utf-8")
        else:
            p.write_text(json.dumps(anchors, ensure_ascii=False, indent=2), encoding="utf-8")
    for n, card in (cards or {}).items():
        p = tmp / "data" / "canon" / "cards" / ("%02d.json" % n)
        p.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(card, str):
            p.write_text(card, encoding="utf-8")
        else:
            p.write_text(json.dumps(card, ensure_ascii=False, indent=2), encoding="utf-8")
    return tmp


def case_inactive():
    print("\n[1] 未配置：不拦旧工作区，明说未生效")
    tmp = make_root(chapters={1: "他推门进去了。", 2: "她又把门关上。"})
    try:
        check("active=False（无锚无锁定句）", ag.active(tmp) is False)
        r = ag.check_book(tmp)
        check("check_book active=False / ok=True", r["active"] is False and r["ok"] is True, r)
        check("summary 明说未生效（不是通过）",
              "未生效（不是通过）" in ag.summary(r), ag.summary(r))
        rc = ag.check_chapter(tmp, 1)
        check("check_chapter 同样未启用", rc["active"] is False and rc["ok"] is True, rc)
        # 只有裁定卡但没有 locked_quotes → 仍不算启用（不误伤写了裁定卡的书）
        tmp2 = make_root(chapters={1: "他推门进去了。"},
                         cards={1: {"chapter": 1, "locked_quotes": []}})
        try:
            check("有裁定卡但 locked_quotes 为空 → 未启用", ag.active(tmp2) is False)
        finally:
            shutil.rmtree(tmp2, ignore_errors=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def case_parse():
    print("\n[2] anchors 解析：两种写法 + 中文别名 + 坏配置不当作通过")
    tmp = make_root(chapters={1: "他走过大厅。", 2: "他说了新的词。"})
    try:
        _json(tmp / "data" / "canon" / "anchors.json", {
            "version": 1,
            "anchors": [
                {"id": "A1", "text": "后颈", "kind": "不许出现", "scope": "整书"},
                {"id": "A2", "text": "2026年5月", "kind": "必须出现", "chapter": 2},
            ],
            "must_exist": ["新的词"],
            "must_not_exist": ["旧词"],
        })
        loaded = ag.load_anchors(tmp)
        check("load_anchors ok", loaded["ok"] is True, loaded.get("error"))
        check("共 4 条锚", len(loaded["anchors"]) == 4, loaded["anchors"])
        a1 = [a for a in loaded["anchors"] if a["id"] == "A1"][0]
        a2 = [a for a in loaded["anchors"] if a["id"] == "A2"][0]
        check("中文别名：不许出现→must_not_exist / 整书→book",
              a1["kind"] == "must_not_exist" and a1["scope"] == "book", a1)
        check("给 chapter 不给 scope 自动按 chapter 作用域",
              a2["scope"] == "chapter" and a2["chapter"] == 2, a2)
        rest = [a for a in loaded["anchors"] if a["id"] not in ("A1", "A2")]
        check("顶层 must_exist / must_not_exist 也认（缺省 book）",
              sorted(a["kind"] for a in rest) == ["must_exist", "must_not_exist"]
              and all(a["scope"] == "book" for a in rest), rest)
        # 坏 JSON
        (tmp / "data" / "canon" / "anchors.json").write_text("{bad json", encoding="utf-8")
        bad = ag.load_anchors(tmp)
        check("坏 JSON → ok=False 且说读不出",
              bad["ok"] is False and "读不出" in (bad.get("error") or ""), bad.get("error"))
        r = ag.check_book(tmp)
        check("坏 JSON 当 issue（不当作通过）",
              r["ok"] is False and any(i["code"] == "bad_anchors" for i in r["issues"]),
              r["issues"])
        # 坏条目：缺 text / kind 不认识 / chapter 作用域缺章号
        _json(tmp / "data" / "canon" / "anchors.json",
              {"anchors": [{"kind": "must_exist"},
                           {"text": "x", "kind": "随便"},
                           {"text": "y", "kind": "must_exist", "scope": "chapter"}]})
        bad2 = ag.load_anchors(tmp)
        check("坏条目逐条点名、ok=False",
              bad2["ok"] is False and "缺 text" in bad2["error"]
              and "kind 不认识" in bad2["error"] and "chapter" in bad2["error"],
              bad2.get("error"))
        # 字符串条目在 anchors 数组里缺 kind
        _json(tmp / "data" / "canon" / "anchors.json", {"anchors": ["裸字符串"]})
        bad3 = ag.load_anchors(tmp)
        check("anchors 数组里的裸字符串 → 坏条目",
              bad3["ok"] is False and "缺 kind" in bad3["error"], bad3.get("error"))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def case_anchor_kinds():
    print("\n[3] 回归锚：复现 / 丢失 / 章级 / 书级")
    tmp = make_root(chapters={1: "他走过大厅，旧词还在。", 2: "他说了新的词。"})
    try:
        _json(tmp / "data" / "canon" / "anchors.json", {
            "anchors": [
                {"id": "A1", "text": "旧词", "kind": "must_not_exist", "scope": "book"},
                {"id": "A2", "text": "新的词", "kind": "must_exist", "scope": "book"},
                {"id": "A3", "text": "只有第一章", "kind": "must_exist",
                 "scope": "chapter", "chapter": 1},
                {"id": "A4", "text": "旧词", "kind": "must_not_exist",
                 "scope": "chapter", "chapter": 2},
            ],
        })
        r = ag.check_book(tmp)
        codes = [(i["code"], i.get("anchor_id"), i.get("chapter")) for i in r["issues"]]
        check("book must_not_exist 出现在 ch1 → anchor_regressed(A1,ch1)",
              ("anchor_regressed", "A1", 1) in codes, codes)
        check("book must_exist 在 ch2 出现 → 不报丢失",
              not any(c[0] == "anchor_missing" and c[1] == "A2" for c in codes), codes)
        check("chapter must_exist 只在 ch1 查 → ch1 缺它 → missing(A3,ch1)",
              ("anchor_missing", "A3", 1) in codes, codes)
        check("chapter must_not_exist 只查 ch2 → ch2 没有 → 不报",
              not any(c[0] == "anchor_regressed" and c[1] == "A4" for c in codes), codes)
        check("summary 点名未通过项", "未通过" in ag.summary(r), ag.summary(r))

        # 把 ch1 的旧词删掉、补上 A3；把 ch2 加回旧词（触发 A4）
        (tmp / "data/chapters/refined/01.md").write_text(
            "他走过大厅，只有第一章。", encoding="utf-8")
        (tmp / "data/chapters/refined/02.md").write_text(
            "他说了新的词，旧词也回来了。", encoding="utf-8")
        r2 = ag.check_book(tmp)
        codes2 = [(i["code"], i.get("anchor_id"), i.get("chapter")) for i in r2["issues"]]
        check("A1 不再在 ch1 复现（旧词只在 ch2 → 报 ch2 不报 ch1）",
              not any(c[1] == "A1" and c[2] == 1 for c in codes2), codes2)
        check("A3 补上后不再丢失",
              not any(c[1] == "A3" for c in codes2), codes2)
        check("A4 在 ch2 复现 → anchor_regressed(A4,ch2)",
              ("anchor_regressed", "A4", 2) in codes2, codes2)

        # 书级 must_exist 全书都找不到 → chapter=None
        _json(tmp / "data" / "canon" / "anchors.json",
              {"must_exist": ["全书都找不到的串"]})
        r3 = ag.check_book(tmp)
        check("书级 must_exist 丢失 → anchor_missing chapter=None",
              any(i["code"] == "anchor_missing" and i.get("chapter") is None
                  for i in r3["issues"]), r3["issues"])
        # check_chapter 不判 book must_exist（由 check_book 汇总）
        rc = ag.check_chapter(tmp, 2)
        check("check_chapter 不判书级 must_exist（不误报）",
              rc["ok"] is True, rc["issues"])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def case_locked_quotes():
    print("\n[4] 作者原句锁定：缺失 / 命中 / 继承 / 归一 / 坏数据")
    tmp = make_root(chapters={1: "他听见一声踩镲。", 2: "她说“握手”，然后就走了。"},
                    cards={1: {"chapter": 1, "time_anchor": "2025-11",
                               "locked_quotes": ["踩镲"]},
                           2: {"chapter": 2, "time_anchor": "2026-05",
                               "inherit": True, "locked_quotes": ["握手"]}})
    try:
        r = ag.check_book(tmp)
        check("锁定句在正文里 → 通过", r["ok"] is True, r["issues"])
        check("summary 记锁定原句数", "锁定原句 2 句" in ag.summary(r), ag.summary(r))
        # 去掉了“踩镲”
        (tmp / "data/chapters/refined/01.md").write_text("他听见一声鼓。", encoding="utf-8")
        r2 = ag.check_book(tmp)
        hit = [i for i in r2["issues"] if i["code"] == "locked_quote_missing"]
        check("踩镲被改掉 → locked_quote_missing（点名 ch1）",
              len(hit) == 1 and hit[0]["chapter"] == 1 and hit[0]["text"] == "踩镲", r2["issues"])
        # 标点归一：ASCII 双引号 vs 中文双引号、空白
        (tmp / "data/chapters/refined/02.md").write_text(
            '她说 "握 手"，然后就走了。', encoding="utf-8")
        r3 = ag.check_chapter(tmp, 2)
        check("标点归一到 text_norm（ASCII 引号）", 
              not any(i["code"] == "locked_quote_missing" for i in r3["issues"]),
              r3["issues"])
        # 空白忽略
        (tmp / "data/chapters/refined/02.md").write_text(
            "她说 “握　手”，然后就走了。", encoding="utf-8")
        r4 = ag.check_chapter(tmp, 2)
        check("空白（含全角空格）忽略",
              not any(i["code"] == "locked_quote_missing" for i in r4["issues"]),
              r4["issues"])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    # inherit: true 继承上一章 locked_quotes；本章缺它 → 报缺失
    tmp = make_root(chapters={1: "第一句有甲。", 2: "第二章没有那句话。"},
                    cards={1: {"chapter": 1, "inherit": False,
                               "locked_quotes": ["第一句有甲"]},
                           2: {"chapter": 2, "inherit": True, "locked_quotes": []}})
    try:
        r = ag.check_chapter(tmp, 2)
        check("inherit: true 继承上一章 locked_quotes → 本章缺 → 报缺失",
              any(i["code"] == "locked_quote_missing" and i["text"] == "第一句有甲"
                  for i in r["issues"]), r["issues"])
        (tmp / "data/chapters/refined/02.md").write_text("第二章也有第一句有甲。", encoding="utf-8")
        r2 = ag.check_chapter(tmp, 2)
        check("本章补上继承来的原句 → 通过", r2["ok"] is True, r2["issues"])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    # 坏 locked_quotes / 坏卡
    tmp = make_root(chapters={1: "正文。"},
                    cards={1: {"chapter": 1, "locked_quotes": 123}})
    try:
        check("locked_quotes 坏类型 → 仍算启用", ag.active(tmp) is True)
        r = ag.check_book(tmp)
        check("坏 locked_quotes → bad_locked_quotes（不当作通过）",
              r["ok"] is False and any(i["code"] == "bad_locked_quotes" for i in r["issues"]),
              r["issues"])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    tmp = make_root(chapters={1: "正文。"}, cards={1: "{bad card"})
    try:
        check("坏卡 JSON → 仍算启用（读不出不当未启用）", ag.active(tmp) is True)
        r = ag.check_book(tmp)
        check("坏卡 JSON → bad_chapter_card",
              r["ok"] is False and any(i["code"] == "bad_chapter_card" for i in r["issues"]),
              r["issues"])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def case_layers_and_missing():
    print("\n[5] 正文层 refined > checked > raw；缺正文不当作通过")
    tmp = make_root(layers={
        ("raw", 1): "旧句在 raw。",
        ("checked", 1): "旧句在 checked。",
        ("refined", 1): "新句在 refined。",
        ("raw", 2): "只有 raw 的一章。",
        ("checked", 2): "checked 覆盖 raw。",
    })
    try:
        _json(tmp / "data" / "canon" / "anchors.json",
              {"must_exist": ["新句在 refined。", "checked 覆盖 raw。"]})
        r = ag.check_book(tmp)
        check("按 refined > checked 取最接近成品层 → 两条都在",
              r["ok"] is True, r["issues"])
        _json(tmp / "data" / "canon" / "anchors.json", {"must_exist": ["旧句在 checked。"]})
        r2 = ag.check_book(tmp)
        check("refined 在时不会退到 checked → 旧句算丢失",
              r2["ok"] is False and any(i["code"] == "anchor_missing" for i in r2["issues"]),
              r2["issues"])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    # 章锚指向不存在的正文 / 有锁定句的章缺正文 / 开启但没有任何章
    tmp = make_root(chapters={1: "只有第一章。"})
    try:
        _json(tmp / "data" / "canon" / "anchors.json",
              {"anchors": [{"text": "x", "kind": "must_exist",
                            "scope": "chapter", "chapter": 2}]})
        r = ag.check_book(tmp)
        check("章锚指向缺正文的第2章 → no_chapter_text",
              any(i["code"] == "no_chapter_text" and i["chapter"] == 2 for i in r["issues"]),
              r["issues"])
        rc = ag.check_chapter(tmp, 2)
        check("check_chapter 缺正文 → no_chapter_text",
              rc["ok"] is False and any(i["code"] == "no_chapter_text" for i in rc["issues"]),
              rc["issues"])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    tmp = make_root(chapters={1: "第一章。"},
                    cards={2: {"chapter": 2, "locked_quotes": ["某句"]}})
    try:
        r = ag.check_book(tmp)
        check("有锁定句的章缺正文 → no_chapter_text（不当作通过）",
              any(i["code"] == "no_chapter_text" and i["chapter"] == 2 for i in r["issues"]),
              r["issues"])
        check("summary 未通过", "未通过" in ag.summary(r), ag.summary(r))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    tmp = make_root()
    try:
        _json(tmp / "data" / "canon" / "anchors.json", {"must_exist": ["x"]})
        r = ag.check_book(tmp)
        check("开启但没有任何章 → no_chapters（不当作通过）",
              r["ok"] is False and any(i["code"] == "no_chapters" for i in r["issues"]),
              r["issues"])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _gen_long(seed=3, target=4200):
    """生成一段汉字段落文本（过 structure / degeneration / 碎段口径用）。"""
    import random
    pool = ("他她它的是了在有人不来去上下天地山水风雨云光暗门窗桌椅灯火茶酒"
            "剑刀机关齿轮锁链绳索封印阵法符文石砖瓦木铜铁银金布衣裘袍靴帽")
    rng = random.Random(seed)
    paras, total, i = [], 0, 0
    while total < target:
        i += 1
        n = rng.randint(180, 260)
        s = "第%d段" % i + "".join(rng.choice(pool) for _ in range(n))
        paras.append(s)
        total += len(s)
    return "\n\n".join(paras)


def case_quality_gate():
    print("\n[6] quality_checklist 收尾闸：回归锚复现 → 退 1；去掉 → 过")
    import quality_checklist as qc
    tmp = make_root(chapters={1: _gen_long()})
    try:
        (tmp / "config").mkdir(parents=True, exist_ok=True)
        (tmp / "config" / "project.yaml").write_text(
            "book:\n  name: 测试书\n  chapters: 1\n  target_words: 6000\n",
            encoding="utf-8")
        (tmp / "data" / "canon").mkdir(parents=True, exist_ok=True)
        # 先把“旧词”埋进正文
        body = _gen_long()
        p = tmp / "data" / "chapters" / "refined" / "01.md"
        p.write_text("开头旧词。\n\n" + body, encoding="utf-8")
        (tmp / "data" / "canon" / "anchors.json").write_text(
            json.dumps({"must_not_exist": ["旧词"]}, ensure_ascii=False), encoding="utf-8")
        orig = {k: getattr(qc, k) for k in
                ("ROOT", "CHAPTERS", "CHAPTERS_RAW", "OUTLINE", "PROJECT", "SETTING")}
        argv_orig = sys.argv
        orig_cwd = os.getcwd()
        try:
            qc.ROOT, qc.CHAPTERS = tmp, tmp / "data" / "chapters" / "refined"
            qc.CHAPTERS_RAW = tmp / "data" / "chapters" / "raw"
            qc.OUTLINE = tmp / "data" / "outline" / "chapters"
            qc.PROJECT = tmp / "config" / "project.yaml"
            qc.SETTING = tmp / "data" / "setting" / "setting.json"
            os.chdir(tmp)
            sys.argv = ["quality_checklist.py"]
            buf = io.StringIO()
            code = None
            with contextlib.redirect_stdout(buf):
                try:
                    qc.main()
                except SystemExit as e:
                    code = e.code
            out = buf.getvalue()
            check("回归锚复现 → 质量闸退 1 且点名", code == 1 and "回归锚" in out,
                  (code, out[-300:]))
            qc.ROOT, qc.CHAPTERS = tmp, tmp / "data" / "chapters" / "refined"
            # 去掉锚 → 同一稿应通过（证明前面的 1 不是别的检查恒红）
            (tmp / "data" / "canon" / "anchors.json").unlink()
            buf2 = io.StringIO()
            code2 = None
            with contextlib.redirect_stdout(buf2):
                try:
                    qc.main()
                except SystemExit as e:
                    code2 = e.code
            out2 = buf2.getvalue()
            check("去掉锚后同一稿退 0（非恒红）",
                  code2 == 0 and "未生效（不是通过）" in out2, (code2, out2[-300:]))
        finally:
            for k, v in orig.items():
                setattr(qc, k, v)
            sys.argv = argv_orig
            os.chdir(orig_cwd)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def case_cli():
    print("\n[7] nfctl anchors：只读 CLI，有 issue 退出码 1，未配置 0")
    import nfctl
    tmp = make_root(chapters={1: "他走过大厅。"})
    try:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc0 = nfctl.main(["--root", str(tmp), "anchors"])
        out0 = buf.getvalue()
        check("未配置 → 退出码 0 且明说未生效",
              rc0 == 0 and "未生效（不是通过）" in out0, (rc0, out0[:200]))

        _json(tmp / "data" / "canon" / "anchors.json",
              {"must_not_exist": ["大厅"]})
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc1 = nfctl.main(["--root", str(tmp), "anchors"])
        out1 = buf.getvalue()
        check("有复现 → 退出码 1", rc1 == 1, (rc1, out1[:200]))
        check("输出点名回归锚复现", "回归锚复现" in out1, out1[:200])

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc2 = nfctl.main(["anchors", "--root", str(tmp), "--json"])
        out2 = buf.getvalue()
        try:
            data = json.loads(out2)
            ok_json = data.get("ok") is False and any(
                i.get("code") == "anchor_regressed" for i in data.get("issues") or [])
        except Exception as e:                               # noqa: BLE001
            data, ok_json = None, False
            out2 = out2 + " | json err: %s" % e
        check("--json 可机读且 ok=False", rc2 == 1 and ok_json, (rc2, out2[:200]))

        # --chapter 过滤：第1章有锚，查不存在的没有；先造第2章
        (tmp / "data/chapters/refined/02.md").write_text("第二章没有那个词。", encoding="utf-8")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc3 = nfctl.main(["anchors", "--root", str(tmp), "--chapter", "2"])
        check("--chapter 2 不复现 → 退出码 0", rc3 == 0, (rc3, buf.getvalue()[:200]))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    print("=" * 66)
    print("回归锚 + 作者原句锁定（P0-3 第一刀）")
    print("=" * 66)
    for fn in (case_inactive, case_parse, case_anchor_kinds, case_locked_quotes,
               case_layers_and_missing, case_quality_gate, case_cli):
        fn()
    print("-" * 66)
    print("通过 %d / 失败 %d" % (len(PASS), len(FAIL)))
    if FAIL:
        print("未通过：" + "、".join(FAIL))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
