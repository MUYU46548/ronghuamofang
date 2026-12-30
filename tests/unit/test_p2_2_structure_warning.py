# -*- coding: utf-8 -*-
"""P2-2 结构预警 / 补丁配额 / 目标闭环 / 读者卡点判据（2026-12-30）。

覆盖：
  1. 相对细纲目标偏差 >15% → 警告；未越线不报；
  2. 章目标闭环：大纲点名的人物缺失 → strong miss，正文出现 → closed=true；
  3. 单轮增删 >20% / 新增 ≥3 段 / 补丁配额（≥3 段或 ≥800 字）→ 预警入账，
     未确认会挡 `block_for_chapter`，确认后清空；普通小改不误报；
  4. 读者卡点：长段 + 模板 6-gram + 冒号/数字多 → 排序靠前；每条带
     diff4 / needs_confirm / risk_record；
  5. CLI structure-warnings（查看/确认）与 reader-stop 可机读。
"""
import io
import json
import shutil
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
                           "  → " + str(detail)[:260] if detail else ""))


def _write(path, text):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


OUTLINE = """## 第1章 起风
- 核心事件：
  1. 林三赶到旧码头。
- 涉及角色：林三
- 场景：旧码头
- 小目标：找到那盏灯。
- 悬念钩子：灯是谁点的。
- 功能：推进
- 衔接：承接上一章。
- 目标字数：1200
"""


def _root():
    tmp = Path(tempfile.mkdtemp(prefix="nf_p22_"))
    _write(tmp / "config" / "project.yaml",
           "book:\n  name: 测试书\n  chapters: 2\n  target_words: [1000, 2000]\n")
    _write(tmp / "data" / "setting" / "setting.json", json.dumps({
        "characters": [{"name": "林三", "role": "船工"}],
        "world": {"locations": [{"name": "旧码头"}], "factions": []},
    }, ensure_ascii=False))
    _write(tmp / "data" / "outline" / "chapters" / "01.md", OUTLINE)
    return tmp


def main():
    from utils import structure_warning as SW
    from utils import reader_stop as RS

    tmp = _root()
    try:
        print("=== 1. 字数偏离细纲目标 ===")
        _write(tmp / "data" / "chapters" / "refined" / "01.md",
               "## 第1章 起风\n\n" + "林三在旧码头。" * 200)   # 1200 汉字左右
        rep = SW.chapter_report(str(tmp), 1)
        check("细纲目标=1200（从细纲目标字数字段读）",
              rep.get("target") == 1200, (rep.get("target"), rep.get("target_source")))
        check("同一目标不误报字数偏离",
              rep.get("deviation_pct") is not None
              and abs(rep["deviation_pct"]) <= 15
              and not any(w["code"] == "outline_deviation"
                          for w in rep.get("warnings") or []),
              rep.get("deviation_pct"))
        _write(tmp / "data" / "chapters" / "refined" / "01.md",
               "## 第1章 起风\n\n" + "林三在旧码头。" * 240)   # ~1440，+20%
        rep2 = SW.chapter_report(str(tmp), 1)
        check("+20% → outline_deviation 警告",
              any(w["code"] == "outline_deviation"
                  for w in rep2.get("warnings") or []),
              rep2.get("deviation_pct"))

        print("\n=== 2. 章目标闭环 ===")
        _write(tmp / "data" / "chapters" / "refined" / "01.md",
               "## 第1章 起风\n\n" + "林三在旧码头。\n\n" * 10)
        rep3 = SW.chapter_report(str(tmp), 1)
        check("人物/场景都出现 → goals.closed=true",
              (rep3.get("goals") or {}).get("closed") is True,
              rep3.get("goals"))
        _write(tmp / "data" / "chapters" / "refined" / "01.md",
               "## 第1章 起风\n\n" + "船工在岸边等了一夜。\n\n" * 10)
        rep4 = SW.chapter_report(str(tmp), 1)
        check("点名人物缺席 → strong_miss 点名林三且 goals.closed=false",
              rep4.get("goals", {}).get("closed") is False
              and any("林三" in (m.get("miss") or [])
                      for m in (rep4.get("goals") or {}).get("strong_miss") or []),
              rep4.get("goals", {}).get("strong_miss"))

        print("\n=== 3. 单轮大改 / 补丁配额 / 确认闸 ===")
        before = "\n\n".join("第%d段写的是雨和风，还有一盏灯。" % i for i in range(10))
        after = before + "\n\n" + "\n\n".join(
            "补写的第%d段把码头上的灯、船、绳子和潮声都写了一遍，写得很长很长。" % i
            for i in range(1, 5))
        rr = SW.check_round(before, after, chapter=1)
        codes = {w["code"] for w in rr.get("warnings") or []}
        check("单轮新增 ≥3 段 → warning", "round_new_paragraphs" in codes, codes)
        check("补丁配额触发（≥3段/≥800字）", rr.get("patch_quota") is True, codes)
        check("单轮增删 >20% → warning", "round_change_pct" in codes, codes)
        entry = SW.record_round(str(tmp), 1, before, after,
                                source="作者手改正文", meta={"layer": "refined"})
        check("预警落账、needs_confirm=true",
              bool(entry) and entry.get("needs_confirm") is True
              and (tmp / "data" / "state" / "structure_warnings.json").is_file(),
              entry and entry.get("id"))
        pend = SW.block_for_chapter(str(tmp), 1)
        check("未确认 → block_for_chapter 挡第 1 章", len(pend) == 1, len(pend))
        ok, _w = SW.confirm(str(tmp), entry["id"], by="作者", note="确认只改这一处")
        check("作者确认成功", ok is True)
        check("确认后 block_for_chapter 清空", SW.block_for_chapter(str(tmp), 1) == [])
        small_before = "雨打在窗台上，屋里静得能听见水声。" * 5
        small_after = small_before + "风。"
        sr = SW.check_round(small_before, small_after, chapter=1)
        check("普通小改不误报结构预警", sr.get("needs_confirm") is False,
              sr.get("change_pct"))

        print("\n=== 4. 读者卡点推演 ===")
        p1 = "他推门进来，把伞靠在墙边。"
        p2 = ("他站在旧码头边。：数字 12345 67890，这里有 123456 7890，还有 2025 年 2026 月。"
              + "的灯在风里晃。" * 12)
        p3 = "雨还在下。"
        text = "\n\n".join([p1, p2, p3])
        rd = RS.predict(text, chapter=1, top=5)
        check("推演产出候选停点", rd.get("active") is True
              and len(rd.get("decisions") or []) >= 1,
              len(rd.get("decisions") or []))
        top = (rd.get("decisions") or [{}])[0]
        check("最高分段落是 p2（长段+模板+冒号数字）",
              top.get("para_index") == 1 and top.get("score", 0) > 0,
              (top.get("para_index"), top.get("score")))
        check("每条带 diff4 / needs_confirm / risk_record",
              all(k in top for k in ("diff4", "needs_confirm", "risk_record"))
              and set(top.get("diff4") or {}) == {"剧情", "角色", "伏笔账", "代价"}
              and top.get("needs_confirm") is True, top.get("diff4"))
        check("按停点分数降序排列",
              all((rd["decisions"][i]["score"] >= rd["decisions"][i + 1]["score"])
                  for i in range(len(rd.get("decisions") or []) - 1)),
              [(x["para_index"], x["score"]) for x in rd.get("decisions") or []])
        book = RS.predict_book(str(tmp))
        check("predict_book 可读盘上章节且有候选",
              book.get("ok") is True and book.get("count", 0) >= 1,
              book.get("count"))

        print("\n=== 5. CLI ===")
        c = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "nfctl.py"),
             "--root", str(tmp), "structure-warnings", "--json"],
            capture_output=True, text=True, encoding="utf-8", timeout=120)
        check("CLI structure-warnings 退出 0", c.returncode == 0, c.stderr[-160:])
        try:
            o = json.loads(c.stdout)
            check("CLI 报告含 thresholds/pending/chapters",
                  all(k in o for k in ("thresholds", "pending", "chapters")))
        except Exception as exc:                              # noqa: BLE001
            check("CLI structure-warnings JSON 可解析", False,
                  "%s: %s" % (exc, c.stdout[:160]))
        c2 = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "nfctl.py"),
             "--root", str(tmp), "reader-stop", "--chapter", "1", "--top", "3",
             "--json"],
            capture_output=True, text=True, encoding="utf-8", timeout=120)
        check("CLI reader-stop 退出 0", c2.returncode == 0, c2.stderr[-160:])
        try:
            o2 = json.loads(c2.stdout)
            check("CLI reader-stop 带 chapters/decisions",
                  (o2.get("chapters") or [{}])[0].get("decisions"))
        except Exception as exc:                              # noqa: BLE001
            check("CLI reader-stop JSON 可解析", False,
                  "%s: %s" % (exc, c2.stdout[:160]))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print()
    print("test_p2_2_structure_warning: %d passed, %d failed" % (len(PASS), len(FAIL)))
    raise SystemExit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
