# -*- coding: utf-8 -*-
"""世界规则闸（2026-12-05）。

## 要治的病（作者原话）

> “很多很浅显的问题都靠我骂，AI 自己根本抓不出来。”
>
> 隔壁项目当场抓到的三条：整本书是**配给制、货币已废除**，正文却写“打扫是外包的”；
> 世界人口很少、执行层是机器人，却给某个机构“加编制派人来”；证据只能靠手抄本子，
> 而这个世界有腕屏与半毫秒时间戳。

绒花墨坊原有判据全在管格式与结构（字数 / 六项结构指标 / 引句能否命中 / 病灶词表），
**没有一条在问“这句话和本书的世界规则矛盾吗”**。本用例锁的就是新补的那条。

## 判据

- 规则表里写下的违禁词，出现在正文里 → 必须命中，并给出章 / 词 / 行号；
- 没写规则表 → 报告必须说“这层没装”，**不许拿 0 命中冒充通过**（空 ≠ 通过）；
- 规则表坏 → 报错，不许静默吞掉；
- severity: warn 的规则命中只提示，不算失败（对应“拿不准的词不要误伤”）；
- 只报不改：正文文件扫描前后必须逐字节相同。

用法：python tests/unit/test_world_rules.py
"""
import io
import shutil
import sys
import tempfile
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from utils.world_rules import (format_report, load_rules, rules_block,  # noqa: E402
                               scan_chapter, scan_text)

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  → " + str(detail)[:220]) if detail else ""))


RULES_YAML = """rules:
  - name: 配给制
    statement: 货币已废除，社会按配给运行；不存在市场买卖、雇佣与付费服务。
    forbidden: [外包, 工资, 薪水, 付费, 雇佣]
    prefer: [配给, 配属, 派工, 调拨]
    severity: error
  - name: 执行层以机器人为主
    statement: 一线执行由机器人承担；写“某机构派人来做某事”前先问这活该不该机器做。
    forbidden: [招人, 招聘]
    prefer: [调派, 机器人]
    severity: warn
"""

CHAPTER = """第10章 十四层

沈砚舟把名单合上。

“打扫是外包的。”他说，“外包的人，只在后勤有一张名单。”

顾行简没有接话。他想起那片挂架——卡挂在上面，谁拿都行。
"""


def make_ws(with_rules=True):
    ws = Path(tempfile.mkdtemp(prefix="nf_world_"))
    (ws / "config").mkdir(parents=True, exist_ok=True)
    (ws / "data" / "chapters" / "refined").mkdir(parents=True, exist_ok=True)
    if with_rules:
        (ws / "config" / "world_rules.yaml").write_text(RULES_YAML, encoding="utf-8")
    (ws / "data" / "chapters" / "refined" / "10.md").write_text(CHAPTER, encoding="utf-8")
    return ws


def main():
    print("[W1] 读规则表")
    ws = make_ws()
    try:
        loaded = load_rules(ws)
        check("读到 2 条规则", len(loaded["rules"]) == 2, len(loaded["rules"]))
        check("source=config", loaded["source"] == "config", loaded["source"])
        check("forbidden 逐词读成列表",
              loaded["rules"][0]["forbidden"] == ["外包", "工资", "薪水", "付费", "雇佣"],
              loaded["rules"][0]["forbidden"])

        print("\n[W2] 命中：配给制世界里写“外包”")
        rep = scan_chapter(10, ws)
        check("命中 1 条规则", len(rep["hits"]) == 1, [h["term"] for h in rep["hits"]])
        check("命中的词就是“外包”", rep["hits"][0]["term"] == "外包",
              rep["hits"][0]["term"])
        check("带行号（能定位到那句）",
              rep["hits"][0]["where"] and rep["hits"][0]["where"][0]["line"] == 5,
              rep["hits"][0]["where"])
        check("带规则原文（作者知道违反了哪条）",
              "配给" in rep["hits"][0]["statement"], rep["hits"][0]["statement"][:40])
        check("给建议用词（不是只说错了）",
              "配属" in (rep["hits"][0]["prefer"] or []), rep["hits"][0]["prefer"])
        check("报错计数 = 2（那句里出现两次，error 级按次数算）", rep["errors"] == 2,
              rep["errors"])

        print("\n[W3] 反证：把“外包”改成“配属”，同一份代码必须不再命中")
        (ws / "data" / "chapters" / "refined" / "10.md").write_text(
            CHAPTER.replace("打扫是外包的", "打扫的人是配属的")
                   .replace("外包的人", "配属的人"), encoding="utf-8")
        rep2 = scan_chapter(10, ws)
        check("改词后 0 命中", rep2["total"] == 0, rep2["total"])
        check("改词后 errors=0", rep2["errors"] == 0, rep2["errors"])

        print("\n[W4] warn 级规则：命中只提示，不算失败")
        (ws / "data" / "chapters" / "refined" / "10.md").write_text(
            "第10章\n\n后勤那边在招人。\n", encoding="utf-8")
        rep3 = scan_chapter(10, ws)
        check("warn 规则命中被记录", rep3["total"] == 1, rep3["total"])
        check("但 errors 仍是 0（不拦）", rep3["errors"] == 0, rep3["errors"])

        print("\n[W5] 只报不改：扫描前后正文逐字节相同")
        before = (ws / "data" / "chapters" / "refined" / "10.md").read_bytes()
        scan_chapter(10, ws)
        after = (ws / "data" / "chapters" / "refined" / "10.md").read_bytes()
        check("正文没被改", before == after)

        print("\n[W6] 空 ≠ 通过：一条规则都没有时必须说出来")
        ws2 = make_ws(with_rules=False)
        try:
            rep4 = scan_chapter(10, ws2)
            text = format_report(rep4)
            check("source=none", rep4["rules_source"] == "none", rep4["rules_source"])
            check("报告明说“没有世界规则”", "没有世界规则" in text, text[:120])
            check("报告不把没表说成通过", "命中 0 处" != text.strip(), text[:80])
        finally:
            shutil.rmtree(ws2, ignore_errors=True)

        print("\n[W7] 规则表坏掉：必须报错，不许静默")
        ws3 = make_ws(with_rules=False)
        try:
            (ws3 / "config" / "world_rules.yaml").write_text(
                "rules: [这不是一个 map]\n", encoding="utf-8")
            loaded3 = load_rules(ws3)
            rep5 = scan_chapter(10, ws3)
            check("坏表读出 error", bool(loaded3.get("error")) or not loaded3["rules"],
                  loaded3)
            shown = format_report(rep5)
            check("报告里能看见规则表的问题",
                  ("读不了" in shown) or ("规则表" in shown), shown[:160])
        finally:
            shutil.rmtree(ws3, ignore_errors=True)

        print("\n[W8] 中文子串口径：词表不做词边界（与病灶词表同一口径）")
        rep6 = scan_text("他把外包给撤了。", load_rules(ws)["rules"])
        check("“外包给”能命中“外包”", rep6["total"] == 1, rep6["total"])

        print("\n[W9] 空表 ≠ 通过：模板自带 rules: [] 时必须说出“这层没生效”")
        ws4 = make_ws(with_rules=False)
        try:
            (ws4 / "config" / "world_rules.yaml").write_text("rules: []\n", encoding="utf-8")
            rep7 = scan_chapter(10, ws4)
            shown7 = format_report(rep7)
            check("空表被报出来", "没有世界规则" in shown7, shown7[:120])
        finally:
            shutil.rmtree(ws4, ignore_errors=True)

        print("\n[W10] 规则也能写在设定集里（setting.json 的 world.rules），两处合并生效")
        ws5 = Path(tempfile.mkdtemp(prefix="nf_world_setting_"))
        try:
            (ws5 / "config").mkdir(parents=True, exist_ok=True)
            (ws5 / "data" / "setting").mkdir(parents=True, exist_ok=True)
            (ws5 / "data" / "chapters" / "raw").mkdir(parents=True, exist_ok=True)
            import json
            (ws5 / "data" / "setting" / "setting.json").write_text(json.dumps({
                "characters": [], "plot_fragments": [], "timeline": [],
                "world": {"locations": {}, "factions": {},
                          "rules": [{"name": "无货币", "statement": "货币已废除。",
                                     "forbidden": ["售价", "价目"], "prefer": ["配给额"]}]},
            }, ensure_ascii=False), encoding="utf-8")
            (ws5 / "data" / "chapters" / "raw" / "10.md").write_text(
                "第10章\n\n“这瓶水售价两块。”\n", encoding="utf-8")
            loaded5 = load_rules(ws5)
            check("从 setting.json 读到规则", len(loaded5["rules"]) == 1,
                  [r["name"] for r in loaded5["rules"]])
            check("source=setting", loaded5["source"] == "setting", loaded5["source"])
            rep8 = scan_chapter(10, ws5)
            check("设定集规则也能命中正文", rep8["total"] == 1, rep8["total"])
        finally:
            shutil.rmtree(ws5, ignore_errors=True)

        print("\n[W11] 写前注入块：有规则才有字，且带违禁词与建议用词")
        block = rules_block(ws)
        check("注入块非空", bool(block.strip()), block[:60])
        check("带规则名与规则原文", ("配给制" in block) and ("货币已废除" in block),
              block[:120])
        check("带“不许出现”词表", "外包" in block and "不许出现" in block, block[:120])
        check("带“该说”", "配属" in block, block[:120])
        empty_ws = make_ws(with_rules=False)
        try:
            check("没有规则时注入块是空串（不占位）",
                  rules_block(empty_ws) == "", repr(rules_block(empty_ws))[:60])
        finally:
            shutil.rmtree(empty_ws, ignore_errors=True)

        print("\n[W12] 写前注入真的接在阶段 4 任务书里（别只在库里躺着）")
        s4 = (ROOT / "scripts" / "stage4_writing.py").read_text(encoding="utf-8")
        check("stage4 里有 _world_rules_block", "def _world_rules_block" in s4)
        check("并且拼进了 writing_rules 变量",
              "_world_rules_block()" in s4 and "writing_rules" in s4, "")
        check("失败只 WARN 不炸整章（写作不能因为规则表坏掉停摆）",
              "世界规则注入失败" in s4, "")
    finally:
        shutil.rmtree(ws, ignore_errors=True)

    print("\n" + "=" * 66)
    print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    if FAIL:
        for f in FAIL:
            print("  FAIL:", f)
        sys.exit(1)
    print("全部通过")


if __name__ == "__main__":
    main()
