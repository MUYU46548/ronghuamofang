# -*- coding: utf-8 -*-
"""改稿前后对比自检（`utils.rewrite_audit` + `nfctl rewrite-audit`，不调模型）。

作者 2026-12-06 原话：

> “我正在手工改稿 OB35，改完进行前后对比，马上有‘哪里要重写’‘为什么要重写’
>  ‘怎么重写’‘绒花墨坊怎么把文写好’的真实判据。”

本用例守六件事：

1. 段落级对齐：改写的段能配上对，删掉的算“整段删除”，新加的算“新增”；
   一行一段、行间没空行的稿子也照样逐段对齐（不能被当成一个巨段）；
2. 归因**只认字面证据**：改前有“似乎/他终于明白/因为所以”、改后没有 → 才记；
3. 压缩/扩写/拆句按比例判，不靠感觉；改成对白按“整段以引号开头”判；
4. 同义改写（字数几乎不变、只换词）记成“重述”，不硬猜作者意图；
5. 判据草案只给**出现 ≥2 次**的归因（一次是偶然，两次才是习惯）；
6. 报告分五节，正好对应用户说的那四句话；CLI 读到不存在的路径退 2，不崩。

专名纪律：夹具全部自造。
用法：python tests/unit/test_rewrite_audit.py
"""
import io
import json
import subprocess
import sys
import tempfile
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))

from utils.rewrite_audit import audit, render  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  → " + str(detail)[:220]) if detail else ""))


# 改前：模糊词 + 总结句 + 解释腔 + 长句 + 感受直说
BEFORE = """她推开门，屋里似乎没有人，只有一盏灯在窗边亮着，她站了很久才走进去，心里想着昨天的雨。

她知道，这里发生过什么。就这样，她坐了整整一夜。

因为下过雨，所以台阶是湿的，于是她放慢了脚步。
"""

# 改后：删模糊/总结/解释，长句拆短，加对白
AFTER = """她推开门。屋里没有人。灯在窗边亮着。

她坐了一夜。

“几点了？”她问。

“……不知道。”屋里的人说。

台阶是湿的。她踩上去，一步一步。
"""

# 同义改写：字数几乎不变、只换词（不该被归因成“删了某某”）
PARA_BEFORE = "他沿着河走，河水很平，一点声音也没有。"
PARA_AFTER = "他顺着河岸往前，河面平静，听不见响动。"

# 改写成对白
DLG_BEFORE = "他说，今天不走了，他得留下。"
DLG_AFTER = "“今天不走了。”他说，他得留下。"


def main():
    # ---------- 1. 段落级对齐与归因 ----------
    print("== 1. 段落级对齐与归因 ==")
    d = audit(BEFORE, AFTER, name="OB35 第一章")
    tags = {a["tag"] for a in d["attributions"]}
    print("    changes=%d 归因=%s" % (d["change_count"],
                                      [(a["tag"], a["count"]) for a in d["attributions"]]))
    check("段数不是一整块（改前 3 段 / 改后 5 段）",
          d["paragraphs"]["before"] == 3 and d["paragraphs"]["after"] == 5,
          d["paragraphs"])
    check("识别出改动（≥3 处）", d["change_count"] >= 3, d["change_count"])
    check("记到了“模糊词”（似乎）", "模糊词" in tags, sorted(tags))
    check("记到了“总结句”（她知道/就这样）", "总结句" in tags, sorted(tags))
    check("记到了“解释腔”（因为/所以/于是）", "解释腔" in tags, sorted(tags))
    check("记到了“拆句”（句长变短）", "拆句" in tags, sorted(tags))
    check("记到了“新增段”（加了两个对白段）", "新增段" in tags, sorted(tags))

    # ---------- 2. 字数与对白 ----------
    mb, ma = d["metrics"]["before"], d["metrics"]["after"]
    print("    汉字 %d → %d；对白段 %d → %d" % (mb["hanzi"], ma["hanzi"],
                                                mb["dialogue_paragraphs"],
                                                ma["dialogue_paragraphs"]))
    check("对比里能看出净减字", ma["hanzi"] < mb["hanzi"])
    check("对白段确实变多了", ma["dialogue_paragraphs"] > mb["dialogue_paragraphs"])

    # ---------- 3. 每条归因都有改法与样板 ----------
    print("== 3. 每条归因自带改法与样板 ==")
    check("每条归因都有 fix", all(a["fix"] for a in d["attributions"]),
          [a["tag"] for a in d["attributions"] if not a["fix"]])
    check("每条归因至少一个样板", all(a["examples"] for a in d["attributions"]),
          [a["tag"] for a in d["attributions"] if not a["examples"]])

    # ---------- 4. 判据草案：只给 ≥2 次的归因 ----------
    print("== 4. 判据草案 ==")
    ids = [c["id"] for c in d["criteria"]]
    weak = [a["tag"] for a in d["attributions"] if a["count"] < 2]
    print("    criteria=%s weak=%s" % (ids, weak))
    check("出现 1 次的归因不进判据", all(("R-" + t) not in ids for t in weak), (weak, ids))
    check("判据里有定量条目（篇幅/句长/对白）",
          any(c["id"] in ("R-篇幅", "R-句长", "R-对白") for c in d["criteria"]), ids)
    check("每条判据都写依据", all(c["basis"] for c in d["criteria"]))

    # ---------- 5. 同义改写记成“重述” ----------
    print("== 5. 同义改写不硬猜 ==")
    d5 = audit(PARA_BEFORE, PARA_AFTER)
    tags5 = sorted({a["tag"] for a in d5["attributions"]})
    print("    tags=%s" % tags5)
    check("字数几乎不变、只换词 → 重述", tags5 == ["重述"], tags5)
    check("重述不进判据", "R-重述" not in [c["id"] for c in d5["criteria"]])

    # ---------- 6. 改成对白 ----------
    print("== 6. 改写成对白 ==")
    d6 = audit(DLG_BEFORE, DLG_AFTER)
    tags6 = sorted({a["tag"] for a in d6["attributions"]})
    print("    tags=%s" % tags6)
    check("叙述句改成引号对白 → 改成对白", "改成对白" in tags6, tags6)

    # ---------- 7. 一行一段的稿子也逐段对齐 ----------
    print("== 7. 一行一段（无空行）也能对齐 ==")
    b7 = "她把伞收了。\n雨还在下。\n她走进巷子。\n"
    a7 = "她把伞收了。\n雨还在下。\n她走进巷子。\n巷口有人等她。\n"
    d7 = audit(b7, a7)
    print("    段数 %s / changes=%d" % (d7["paragraphs"], d7["change_count"]))
    check("改前 3 段、改后 4 段（不是 1 段）",
          d7["paragraphs"] == {"before": 3, "after": 4}, d7["paragraphs"])
    check("只多出一段（新增）", d7["change_count"] == 1, d7["change_count"])

    # ---------- 8. 报告五节 ----------
    print("== 8. 报告分节 ==")
    text = render(d)
    for sec in ("一、总量", "二、哪里要重写", "三、为什么要重写",
                "四、怎么重写", "五、绒花墨坊怎么把文写好"):
        check("报告含“%s”" % sec, sec in text)

    # ---------- 9. CLI ----------
    print("== 9. CLI ==")
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        b, a = root / "before.md", root / "after.md"
        b.write_text(BEFORE, encoding="utf-8")
        a.write_text(AFTER, encoding="utf-8")
        c = subprocess.run([sys.executable, str(REPO / "scripts" / "nfctl.py"),
                            "rewrite-audit", "--before", str(b), "--after", str(a),
                            "--name", "夹具", "--json"],
                           capture_output=True, text=True, encoding="utf-8")
        print("    rc=%s" % c.returncode)
        check("CLI 退出码 0", c.returncode == 0, c.returncode)
        try:
            payload = json.loads(c.stdout)
            ok_json = payload.get("change_count", 0) >= 3 and payload.get("criteria") is not None
        except Exception as e:                              # noqa: BLE001
            payload, ok_json = {}, False
            print("    JSON 解析失败：%s / %s" % (e, c.stdout[:200]))
        check("--json 给机读结果", bool(ok_json), str(payload)[:160])

        c2 = subprocess.run([sys.executable, str(REPO / "scripts" / "nfctl.py"),
                             "rewrite-audit", "--before", str(root / "nope.md"),
                             "--after", str(a)],
                            capture_output=True, text=True, encoding="utf-8")
        check("路径不存在 → 退出码 2（不崩）", c2.returncode == 2, c2.returncode)

    print("\n%d 通过 / %d 失败" % (len(PASS), len(FAIL)))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
