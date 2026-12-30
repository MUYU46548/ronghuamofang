# -*- coding: utf-8 -*-
"""逐句 provenance（P0-3 第二刀，2026-12-30）判据。

覆盖：
  1. 句子切分（跳标题/空行、标点归一再做 key）；
  2. 作者手改：新/改句 = 作者改动，未动句保持旧来源；
  3. 采用候选：新句 = AI 改写；
  4. 锁定原句永远标 作者确认(锁定)（即使账里旧来源是别的）；
  5. 坏 JSON / 找不到正文 -> 明确 ok=False + error，不冒充全部未记录；
  6. 层级推断：raw=墨坊生成，checked/refined=AI 改写；
  7. CLI 读口 `nfctl.py provenance --chapter 1 --json` 真跑。
"""
import io
import json
import subprocess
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


def main():
    from utils import provenance as pv

    print("=== 1. 句子切分 / key ===")
    sents = pv.split_sentences("## 第1章\n\n他走了。她问：“去哪？”\n\n窗外下雨了")
    check("标题行不进入句子", all("第1章" not in s for s in sents), sents)
    check("按句末标点拆句", len(sents) == 3, sents)
    k1 = pv.sentence_key("他走了。")
    k2 = pv.sentence_key(" 他走了！ ")
    check("同句换标点/空白 key 相同", k1 == k2 and k1, (k1, k2))

    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        write(root / "data" / "chapters" / "refined" / "01.md",
              "## 第1章 开头\n\n这是旧的墨坊生成句子。作者原句在此。\n")

        print("=== 2. 作者手改：新/改句=作者改动，未动句保持 ===")
        old = "## 第1章 开头\n\n这是旧的墨坊生成句子。作者原句在此。\n"
        new = "## 第1章 开头\n\n这是新的作者改动句子。作者原句在此。\n"
        ok, info = pv.record_change(root, 1, old, new, pv.SOURCE_AUTHOR_EDIT,
                                    old_default=pv.SOURCE_MOFANG)
        check("record_change 返回成功", ok, info)
        led = pv.load(root)
        check("账本读得出", led["ok"] and led["exists"], led)
        entries = (led["chapters"].get("1") or {})
        srcs = {e.get("source") for e in entries.values()}
        check("账本里出现作者改动", pv.SOURCE_AUTHOR_EDIT in srcs, srcs)
        # 当前正文用 record_change 的 new 写盘，才能汇总
        write(root / "data" / "chapters" / "refined" / "01.md", new)
        res = pv.summarize(str(root), 1)
        check("summary 成功", res.get("ok"), res.get("error"))
        by_text = {r["text"]: r["source"] for r in res["sentences"]}
        check("改过的句子标 作者改动",
              by_text.get("这是新的作者改动句子。") == pv.SOURCE_AUTHOR_EDIT, by_text)
        check("没动过的句子未被误标成作者改动",
              by_text.get("作者原句在此。") == pv.SOURCE_MOFANG, by_text)

        print("=== 3. 锁定句优先（作者确认(锁定)） ===")
        write(root / "data" / "canon" / "cards" / "01.json", json.dumps(
            {"time_anchor": "第1章", "locked_quotes": ["作者原句"]},
            ensure_ascii=False))
        res2 = pv.summarize(str(root), 1)
        by_text2 = {r["text"]: r["source"] for r in res2["sentences"]}
        check("锁定原句标 作者确认(锁定)",
              by_text2.get("作者原句在此。") == pv.SOURCE_LOCKED, by_text2)
        check("汇总 counts 有 作者确认(锁定)",
              (res2.get("counts") or {}).get(pv.SOURCE_LOCKED) == 1, res2.get("counts"))

        print("=== 4. 采用候选 -> AI 改写 ===")
        write(root / "data" / "chapters" / "checked" / "01.md",
              "## 第1章 开头\n\n这是候选改写的句子。作者原句在此。\n")
        # 模拟写前快照与写后调用
        before = {"checked": "## 第1章 开头\n\n旧的候选句子。作者原句在此。\n"}
        write(root / "data" / "chapters" / "checked" / "01.md",
              "## 第1章 开头\n\n这是候选改写的句子。作者原句在此。\n")
        ok2, info2 = pv.record_layer_changes(root, 1, before, pv.SOURCE_AI_REWRITE)
        check("record_layer_changes 成功", ok2, info2)
        # 当前 refined 层已经存在，summary 会取 refined；单独查 checked 文本以验标签
        checked_text = (root / "data" / "chapters" / "checked" / "01.md").read_text(encoding="utf-8")
        r3 = pv.summarize(str(root), 1, text=checked_text, layer="checked")
        by_text3 = {r["text"]: r["source"] for r in r3["sentences"]}
        check("新句标 AI 改写",
              by_text3.get("这是候选改写的句子。") == pv.SOURCE_AI_REWRITE, by_text3)

        print("=== 5. 层级推断（未记录句） ===")
        with tempfile.TemporaryDirectory() as td2:
            r2 = Path(td2)
            write(r2 / "data" / "chapters" / "raw" / "02.md", "## 第2章\n\n未见过来源。")
            rr = pv.summarize(str(r2), 2)
            check("raw 未记录 -> 墨坊生成",
                  rr["sentences"][0]["source"] == pv.SOURCE_MOFANG, rr)
            write(r2 / "data" / "chapters" / "refined" / "02.md", "## 第2章\n\n未见过来源。")
            rr2 = pv.summarize(str(r2), 2)
            check("refined 未记录 -> AI 改写",
                  rr2["sentences"][0]["source"] == pv.SOURCE_AI_REWRITE, rr2)

        print("=== 6. 坏 JSON / 找不到正文不冒充通过 ===")
        bad = root / "data" / "canon" / "provenance.json"
        original = bad.read_text(encoding="utf-8")
        bad.write_text("{not json", encoding="utf-8")
        bl = pv.load(root)
        check("坏 JSON -> load ok=False", bl["ok"] is False and bl["error"], bl)
        bs = pv.summarize(str(root), 1)
        check("坏 JSON -> summary ok=False + error（不是全部未记录）",
              bs["ok"] is False and "provenance.json" in bs["error"], bs)
        okb, infob = pv.record_change(root, 1, "旧句。", "新句。", pv.SOURCE_AUTHOR_EDIT)
        check("坏 JSON -> 写入不覆盖", okb is False and bad.read_text(encoding="utf-8") == "{not json",
              (okb, infob))
        bad.write_text(original, encoding="utf-8")
        with tempfile.TemporaryDirectory() as td3:
            r3 = Path(td3)
            em = pv.summarize(str(r3), 99)
            check("找不到正文 -> ok=False + error",
                  em["ok"] is False and "找不到正文" in em["error"], em)

        print("=== 7. CLI 读口 ===")
        # 还原一个带正文和账本的临时根给 CLI 跑
        with tempfile.TemporaryDirectory() as td4:
            r4 = Path(td4)
            write(r4 / "data" / "chapters" / "refined" / "01.md", "## 第1章\n\n他走了。\n")
            p = subprocess.run(
                [sys.executable, str(ROOT / "scripts" / "nfctl.py"),
                 "provenance", "--root", str(r4), "--chapter", "1", "--json"],
                capture_output=True, text=True, encoding="utf-8",
                errors="replace", cwd=str(ROOT), timeout=120)
            check("CLI 退出码 0", p.returncode == 0, (p.returncode, p.stderr[-200:]))
            try:
                jd = json.loads(p.stdout)
            except Exception as e:                             # noqa: BLE001
                jd = {"_err": str(e)}
            check("CLI 输出 JSON 含逐句来源",
                  jd.get("ok") is True and jd.get("sentences", [{}])[0].get("source"),
                  jd)

    print()
    print("test_provenance: %d passed, %d failed" % (len(PASS), len(FAIL)))
    raise SystemExit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
