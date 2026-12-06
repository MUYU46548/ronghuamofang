# -*- coding: utf-8 -*-
"""设定集 + 大纲体检自检（`utils.doc_audit` + `nfctl doc-audit`，不调模型）。

守六件事：

1. 每条命中都带“文件 + 条目 + 原句”—— 没原句的命中等于让人自己去猜；
2. 同名条目跨文件说法不一要报（设定集 vs 素材卡）；
3. 时间线倒序 / 章数对不上 / 卷弧断档 → 硬矛盾（退出码 1）；
4. 空字段、只有名字、疑似陌生的人地 → 报出来但只是“要看一眼”；
5. 同名两条时，跨文件对账要拿**内容最全**的那条去比（空壳条目不许把真条目盖掉）；
6. 没有任何东西可查时明说“没查到”，**不拿 0 命中冒充通过**。

专名纪律：夹具全部自造，不碰真实素材的专名。
用法：python tests/unit/test_doc_audit.py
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

from utils.doc_audit import collect, render_report  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  → " + str(detail)[:240]) if detail else ""))


def w(root, rel, text):
    p = Path(root) / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


def setting_json(chars=None, locations=None, timeline=None):
    return json.dumps({
        "characters": chars if chars is not None else [
            {"name": "黎野", "role": "巡夜人", "traits": ["沉默"],
             "snippet": "码头上认路的人"},
            {"name": "阿樵", "role": "引路人", "traits": ["急性子"],
             "snippet": "熟路"},
        ],
        "world": {"locations": locations if locations is not None else
                  [{"name": "灰堤", "description": "退潮才露出来的旧堤"}],
                  "factions": [], "magic_system": [], "items": []},
        "plot_fragments": [{"id": "f001", "summary": "断锚", "status": "unused"}],
        "timeline": timeline if timeline is not None else [
            {"event": "灰堤塌了一角", "year": 5},
            {"event": "旧闸口被锁", "year": 6},
        ],
    }, ensure_ascii=False, indent=2)


def global_md(expected=3, plan=None, acts=None):
    plan = plan if plan is not None else [
        "- 第1章：黎野在灰堤捡到断锚",
        "- 第2章：阿樵带来消息",
        "- 第3章：灰堤的闸口开了",
    ]
    acts = acts if acts is not None else {"起": "开篇。", "承": "发展。",
                                         "转": "转折。", "合": "收束。"}
    return ("# 雾港记 整体大纲\n\n"
            + "\n\n".join("## %s\n%s" % (k, v) for k, v in acts.items())
            + "\n\n## 关键节点\n- 节点1：断锚出现\n\n"
            + "## 预计章节数\n%d\n\n" % expected
            + "## 章节规划\n" + "\n".join(plan) + "\n")


def chapter_md(n, people="黎野"):
    return ("# 第%d章 断锚\n\n- 核心事件：黎野在灰堤捡到断锚\n"
            "- 涉及角色：%s\n- 功能：推进\n" % (n, people))


def build_clean(root):
    w(root, "config/project.yaml",
      'book:\n  name: "雾港记"\n  genre: "悬疑"\n  chapters: 3\n  target_words: 15000\n')
    w(root, "config/system.yaml", "chapter:\n  target_words: [4000, 5000]\n")
    w(root, "materials/raw/角色黎野.md",
      "# 角色：黎野\n\n## 基本信息\n\n- 身份：巡夜人\n- 简介：码头上认路的人\n")
    w(root, "data/setting/setting.json", setting_json())
    w(root, "data/outline/global.md", global_md())
    for n in (1, 2, 3):
        w(root, "data/outline/chapters/%02d.md" % n, chapter_md(n))
    w(root, "data/outline/volumes/plan.json",
      json.dumps({"version": 1, "volumes": {"1": {"start": 1, "end": 3}}},
                 ensure_ascii=False))


def case(title):
    """开一个干净工作区，交给用例改坏。"""
    td = tempfile.TemporaryDirectory()
    root = Path(td.name)
    build_clean(root)
    print("== %s ==" % title)
    return td, root


def checks_of(d):
    return [f["check"] for f in d["findings"]]


def main():
    # ---------- 1. 干净工作区：0 命中，且明说“没查到” ----------
    td, root = case("1. 干净工作区")
    d = collect(root)
    text = render_report(d)
    print("    counts=%s" % d["counts"])
    check("干净工作区没有命中", not d["findings"], d["findings"][:2])
    check("counts.error == 0", d["counts"]["error"] == 0)
    check("报告明说“没查到（0 处命中）”而不是“全部通过”", "没查到（0 处命中）" in text)
    td.cleanup()

    # ---------- 2. 设定集同名两条 ----------
    td, root = case("2. 设定集同名两条")
    w(root, "data/setting/setting.json", setting_json(chars=[
        {"name": "黎野", "role": "巡夜人", "traits": ["沉默"], "snippet": "认路"},
        {"name": "黎野", "role": "修船匠", "traits": ["寡言"], "snippet": "修船"},
        {"name": "阿樵", "role": "引路人", "traits": [], "snippet": "熟路"},
    ]))
    d = collect(root)
    hit = [f for f in d["findings"] if f["check"] == "setting.dup_name"]
    check("同名两条判硬矛盾", bool(hit) and d["counts"]["error"] >= 1)
    check("原句里有名字和次数", bool(hit) and "黎野" in hit[0]["quote"]
          and "2 次" in hit[0]["quote"], hit and hit[0]["quote"])
    td.cleanup()

    # ---------- 3. 只有名字 / 字段空着 ----------
    td, root = case("3. 只有名字 / 角色定位空着")
    w(root, "data/setting/setting.json", setting_json(chars=[
        {"name": "黎野"},
        {"name": "阿樵", "role": "", "traits": ["急性子"], "snippet": "熟路"},
    ]))
    d = collect(root)
    codes = checks_of(d)
    f_name = [f for f in d["findings"] if f["check"] == "setting.name_only"]
    f_role = [f for f in d["findings"] if f["check"] == "setting.role_empty"]
    check("只有名字 → setting.name_only", bool(f_name), codes)
    check("有内容但定位空 → setting.role_empty", bool(f_role), codes)
    check("两条都带原句", all(f["quote"] for f in f_name + f_role),
          [f["quote"] for f in f_name + f_role])
    check("这两条只算“要看一眼”（不进 error）",
          all(f["severity"] == "warn" for f in f_name + f_role))
    td.cleanup()

    # ---------- 4. 世界条目只有名字 ----------
    td, root = case("4. 地点条目只有名字")
    w(root, "data/setting/setting.json",
      setting_json(locations=[{"name": "灰堤"}, {"name": "旧闸口", "description": "退潮露出来"}]))
    d = collect(root)
    hit = [f for f in d["findings"] if f["check"] == "setting.world_name_only"]
    check("只有名字的地点被点名", bool(hit), checks_of(d))
    check("条目名带类目", bool(hit) and "locations/" in hit[0]["entry"],
          hit and hit[0]["entry"])
    td.cleanup()

    # ---------- 5. 时间线倒序 ----------
    td, root = case("5. 时间线倒序")
    w(root, "data/setting/setting.json", setting_json(timeline=[
        {"event": "灰堤塌了一角", "year": 12},
        {"event": "旧闸口被锁", "year": 9},
    ]))
    d = collect(root)
    hit = [f for f in d["findings"] if f["check"] == "setting.timeline_order"]
    check("倒序判硬矛盾", bool(hit) and hit[0]["severity"] == "error")
    check("原句含两个事件与年份",
          bool(hit) and "灰堤塌了一角" in hit[0]["quote"] and "旧闸口被锁" in hit[0]["quote"],
          hit and hit[0]["quote"])
    td.cleanup()

    # ---------- 6. 跨文件说法不一（设定集 vs 素材卡） ----------
    td, root = case("6. 跨文件说法不一")
    w(root, "materials/raw/角色黎野.md",
      "# 角色：黎野\n\n## 基本信息\n\n- 身份：修船匠\n- 简介：码头上认路的人\n")
    d = collect(root)
    hit = [f for f in d["findings"] if f["check"] == "setting.cross_file"]
    check("同一个人两处说法不一 → 硬矛盾", bool(hit) and hit[0]["severity"] == "error",
          checks_of(d))
    check("原句带素材卡文件名与两处取值",
          bool(hit) and "角色黎野.md" in hit[0]["quote"]
          and "修船匠" in hit[0]["quote"] and "巡夜人" in hit[0]["quote"],
          hit and hit[0]["quote"])
    td.cleanup()

    # ---------- 7. 子串差异不算矛盾 ----------
    td, root = case("7. 子串差异不算矛盾")
    w(root, "materials/raw/角色黎野.md",
      "# 角色：黎野\n\n## 基本信息\n\n- 身份：巡夜人（夜班）\n- 简介：码头上认路的人\n")
    d = collect(root)
    check("“巡夜人” vs “巡夜人（夜班）” 不报矛盾",
          not [f for f in d["findings"] if f["check"] == "setting.cross_file"],
          checks_of(d))
    td.cleanup()

    # ---------- 8. 同名两条时，空壳条目不许盖掉真条目 ----------
    td, root = case("8. 同名声明的“最全那条”参与对账")
    w(root, "data/setting/setting.json", setting_json(chars=[
        {"name": "黎野", "role": "", "traits": [], "snippet": ""},
        {"name": "黎野", "role": "巡夜人", "traits": ["沉默"], "snippet": "认路"},
        {"name": "阿樵", "role": "引路人", "traits": [], "snippet": "熟路"},
    ]))
    w(root, "materials/raw/角色黎野.md",
      "# 角色：黎野\n\n## 基本信息\n\n- 身份：修船匠\n")
    d = collect(root)
    hit = [f for f in d["findings"] if f["check"] == "setting.cross_file"]
    check("照样能报出跨文件矛盾（不被空壳条目吞掉）", bool(hit), checks_of(d))
    td.cleanup()

    # ---------- 9. 大纲章数对不上 ----------
    td, root = case("9. 大纲章数对不上")
    w(root, "data/outline/global.md", global_md(expected=5))
    d = collect(root)
    hit = [f for f in d["findings"] if f["check"] == "outline.chapter_count"]
    check("预计章节数 5 vs 配置 3 → 硬矛盾",
          bool(hit) and hit[0]["severity"] == "error", checks_of(d))
    check("原句含两边数字", bool(hit) and "5" in hit[0]["quote"] and "3" in hit[0]["quote"],
          hit and hit[0]["quote"])
    td.cleanup()

    # ---------- 10. 章节规划条数对不上 / 只有标题 ----------
    td, root = case("10. 章节规划缺条 / 空概要")
    w(root, "data/outline/global.md", global_md(plan=[
        "- 第1章：黎野在灰堤捡到断锚",
        "- 第2章：",
    ]))
    d = collect(root)
    codes = checks_of(d)
    check("条数 2 vs 3 → outline.plan_count", "outline.plan_count" in codes, codes)
    hit = [f for f in d["findings"] if f["check"] == "outline.plan_empty"]
    check("空概要被点名且原句是那一行", bool(hit) and "- 第2章：" in hit[0]["quote"],
          hit and hit[0]["quote"])
    td.cleanup()

    # ---------- 11. 章大纲点名了设定里没有的人 ----------
    td, root = case("11. 陌生角色")
    w(root, "data/outline/chapters/02.md", chapter_md(2, people="黎野、白鸦"))
    d = collect(root)
    hit = [f for f in d["findings"] if f["check"] == "outline.unknown_person"]
    check("“白鸦”被点名（疑似）", bool(hit) and any("白鸦" in f["detail"] for f in hit),
          [f["detail"] for f in hit])
    check("原句是“涉及角色”那一行",
          bool(hit) and "涉及角色" in hit[0]["quote"], hit and hit[0]["quote"])
    check("只是 warn，不算硬矛盾", all(f["severity"] == "warn" for f in hit))
    td.cleanup()

    # ---------- 12. 陌生地名 ----------
    td, root = case("12. 陌生地名")
    w(root, "data/outline/global.md", global_md(plan=[
        "- 第1章：黎野在灰堤捡到断锚",
        "- 第2章：阿樵传信到陌上城",
        "- 第3章：灰堤的闸口开了",
    ]))
    d = collect(root)
    hit = [f for f in d["findings"] if f["check"] == "outline.unknown_place"]
    check("“陌上城”被点名", any("陌上城" in f["detail"] for f in hit),
          [f["detail"] for f in hit])
    check("已有地名“灰堤”不误报", not any("灰堤" in f["detail"] for f in hit),
          [f["detail"] for f in hit])
    td.cleanup()

    # ---------- 13. 卷弧断档 / 没盖满 ----------
    td, root = case("13. 卷弧断档")
    w(root, "data/outline/volumes/plan.json",
      json.dumps({"version": 1,
                  "volumes": {"1": {"start": 1, "end": 1}, "2": {"start": 3, "end": 3}}},
                 ensure_ascii=False))
    d = collect(root)
    codes = checks_of(d)
    check("第 2 章断档 → outline.volume_gap", "outline.volume_gap" in codes, codes)
    check("断档是硬矛盾",
          all(f["severity"] == "error" for f in d["findings"]
              if f["check"] == "outline.volume_gap"))
    td.cleanup()

    td, root = case("13b. 卷弧没盖满")
    w(root, "data/outline/volumes/plan.json",
      json.dumps({"version": 1, "volumes": {"1": {"start": 1, "end": 2}}},
                 ensure_ascii=False))
    d = collect(root)
    check("没盖满全书 → outline.volume_tail", "outline.volume_tail" in checks_of(d),
          checks_of(d))
    td.cleanup()

    # ---------- 14. 空工作区：没查到就说明没查到 ----------
    print("== 14. 空工作区 ==")
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        d = collect(root)
        text = render_report(d)
        check("空工作区没有误报命中", not d["findings"], d["findings"][:2])
        check("notes 里明说没查到设定集/大纲/卷弧",
              any("设定集" in n for n in d["notes"])
              and any("大纲" in n for n in d["notes"])
              and any("卷弧" in n for n in d["notes"]), d["notes"])
        check("报告里出现“没查到”", "没查到" in text)
        check("总结里不冒充通过（出现“空 ≠ 通过”）", "空 ≠ 通过" in d["summary"],
              d["summary"])

    # ---------- 15. CLI 退出码 ----------
    print("== 15. CLI 退出码 ==")
    td, root = case("15a. 干净 → 0")
    c0 = subprocess.run([sys.executable, str(REPO / "scripts" / "nfctl.py"),
                         "--root", str(root), "doc-audit", "--json"],
                        capture_output=True, text=True, encoding="utf-8")
    print("    rc=%s" % c0.returncode)
    check("干净工作区 → 退出码 0", c0.returncode == 0, c0.returncode)
    try:
        payload = json.loads(c0.stdout)
        check("--json 结构完整（findings/counts/notes）",
              all(k in payload for k in ("findings", "counts", "notes")),
              list(payload))
    except Exception as e:                                  # noqa: BLE001
        check("--json 结构完整（findings/counts/notes）", False, e)
    td.cleanup()

    td, root = case("15b. 硬矛盾 → 1")
    w(root, "data/setting/setting.json", setting_json(timeline=[
        {"event": "后发生的事", "year": 9},
        {"event": "先发生的事", "year": 3},
    ]))
    c1 = subprocess.run([sys.executable, str(REPO / "scripts" / "nfctl.py"),
                         "--root", str(root), "doc-audit"],
                        capture_output=True, text=True, encoding="utf-8")
    print("    rc=%s" % c1.returncode)
    check("硬矛盾 → 退出码 1", c1.returncode == 1, c1.returncode)
    check("文本报告带“原句”", "原句" in c1.stdout)
    td.cleanup()

    print("\n%d 通过 / %d 失败" % (len(PASS), len(FAIL)))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
