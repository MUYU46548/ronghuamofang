# -*- coding: utf-8 -*-
"""世界规则卡回归（2026-12-22，12-13 报告卡 7）。

钉住：
1. 草稿转换：现有两处规则条目 → 结构化卡（字段上限 / severity 映射 /
   forbidden+prefer 并入正文 / 例外拆成 condition 与 effect）；status 固定待作者确认；
2. 例外的条件与效果分开存放；超过 20 条 / 500 字 / 100 个对象的截断与警告；
   规则正文超 2000 字不生成该条草稿（不静默截断）；
3. 同名同正文重复跑跳过（幂等）；所有写入口要求 confirmed=True；
4. 确认前草稿不出现在写作上下文（writing_context）里；确认后出现且字段在白名单内；
   放弃后不出现；
5. 已确认/已放弃不能反悔；坏文件抛 RuleCardError；体检流程不调模型。

用法：python tests/unit/test_world_rule_cards.py
"""
import hashlib
import io
import json
import shutil
import sys
import tempfile
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from utils import world_rule_cards as WRC                      # noqa: E402
from utils import writing_context as WC                        # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                          ("  -> " + str(detail)[:240]) if (detail and not cond) else ""))


def _fixture():
    tmp = Path(tempfile.mkdtemp(prefix="nf_wrc_"))
    for d in ("data/setting", "data/state", "data/chapters/raw", "config"):
        (tmp / d).mkdir(parents=True, exist_ok=True)
    (tmp / "config/world_rules.yaml").write_text(
        "rules:\n"
        "  - name: 配给制\n"
        "    statement: 货币已废除，一切供给按配额发放。\n"
        "    forbidden: [外包, 工资, 小费]\n"
        "    prefer: [配给, 派工]\n"
        "    severity: error\n"
        "    exceptions: [\"战时紧急：可临时以物易物\", {\"condition\": \"外宾来访\", \"effect\": \"可用访客券\"}]\n"
        "  - name: 机器人执行\n"
        "    statement: 执行层以机器人为准。\n"
        "    severity: warn\n",
        encoding="utf-8")
    (tmp / "data/setting/setting.json").write_text(json.dumps({
        "characters": [], "world": {
            "locations": [], "factions": [], "items": [], "magic_system": [],
            "rules": [
                {"name": "夜间宵禁", "category": "治安", "statement": "入夜后不得在闸口外点灯。",
                 "scope_type": "entities", "scope_entity_ids": ["loc1", "loc2"],
                 "enforcement": "违反者罚工分", "rule_order": 2,
                 "exceptions": [{"condition": "救护", "effect": "可点灯"},
                                {"条件": "庆典", "效果": "可点灯"}]},
                {"name": "全局规则示例", "category": "世界", "statement": "所有船只靠左航行。",
                 "scope_type": "global", "scope_entity_ids": ["loc1"], "rule_order": 5},
            ]},
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    (tmp / "data/chapters/raw/01.md").write_text("第一章\n正文。\n", encoding="utf-8")
    return tmp


def _tree_hash(root):
    out = {}
    for p in sorted(Path(root).rglob("*")):
        if p.is_file():
            out[str(p.relative_to(root)).replace("\\", "/")] = hashlib.sha256(
                p.read_bytes()).hexdigest()
    return out


def main():
    tmp = _fixture()
    try:
        print("\n[1] 草稿转换：两处规则来源 → 待作者确认")
        ok, msg = WRC.draft_from_sources(tmp)
        check("draft_from_sources 无 confirmed=True 拒绝", (not ok) and "确认" in str(msg), msg)
        check("拒绝后不创建规则卡文件", not WRC.cards_path(tmp).exists())
        ok, res = WRC.draft_from_sources(tmp, confirmed=True)
        check("draft_from_sources(confirmed=True) 成功", ok, res)
        cards = res.get("cards") or []
        check("4 条来源规则 → 4 条草稿", len(cards) == 4, len(cards))
        by_name = {c["name"]: c for c in cards}
        check("草稿状态固定 pending_confirmation",
              all(c["status"] == "pending_confirmation" for c in cards))
        check("ID 为 wr-0001..0004", [c["id"] for c in cards] ==
              ["wr-0001", "wr-0002", "wr-0003", "wr-0004"], [c["id"] for c in cards])

        r = by_name["配给制"]
        check("statement 并入 forbidden/prefer",
              "货币已废除" in r["statement"] and "禁止出现：外包、工资、小费" in r["statement"]
              and "建议改用：配给、派工" in r["statement"], r["statement"])
        check("severity=error → enforcement 映射",
              r["enforcement"] == "违反即失败（error）", r["enforcement"])
        check("类别缺省为未分类；范围为 global 且对象清空",
              r["category"] == "未分类" and r["scope_type"] == "global"
              and r["scope_entity_ids"] == [], r)
        exs = r["exceptions"]
        check("例外拆成条件 + 效果（字符串冒号拆分）",
              len(exs) == 2 and all(set(e) == {"condition", "effect"} for e in exs)
              and exs[0] == {"condition": "战时紧急", "effect": "可临时以物易物"}, exs)
        check("例外字典键兼容 condition/effect",
              exs[1] == {"condition": "外宾来访", "effect": "可用访客券"}, exs[1])
        check("每条都有来源指针", all(c.get("source", "").startswith(
            ("config/world_rules.yaml#", "data/setting/setting.json#")) for c in cards))

        r2 = by_name["夜间宵禁"]
        check("已有 category / enforcement / rule_order 原样保留",
              r2["category"] == "治安" and r2["enforcement"] == "违反者罚工分"
              and r2["rule_order"] == 2, r2)
        check("限定对象范围保留 scope_entity_ids",
              r2["scope_type"] == "entities" and r2["scope_entity_ids"] == ["loc1", "loc2"],
              r2)
        exs2 = r2["exceptions"]
        check("中文键 条件/效果 也拆开",
              exs2 == [{"condition": "救护", "effect": "可点灯"},
                       {"condition": "庆典", "effect": "可点灯"}], exs2)
        r3 = by_name["全局规则示例"]
        check("global 时 scope_entity_ids 清空", r3["scope_entity_ids"] == []
              and r3["rule_order"] == 5, r3)
        r4 = by_name["机器人执行"]
        check("severity=warn → 只提示（warn）", r4["enforcement"] == "只提示（warn）",
              r4["enforcement"])

        print("\n[2] 幂等 + 保存位置")
        ok2, res2 = WRC.draft_from_sources(tmp, confirmed=True)
        check("重复跑：不重复生成（created=0, skipped=4）",
              ok2 and res2["created"] == 0 and len(res2["skipped"]) == 4, res2.get("summary"))
        data = json.loads(WRC.cards_path(tmp).read_text(encoding="utf-8"))
        check("文件在 data/state/world_rule_cards.json，4 张卡",
              WRC.cards_path(tmp).name == "world_rule_cards.json"
              and len(data["cards"]) == 4 and data["schema"] == 1, data.get("schema"))
        check("只写规则卡文件、不写其他文件",
              sorted(k for k in _tree_hash(tmp) if k not in (
                  "data/state/world_rule_cards.json",) and
                  not any(k.startswith(p) for p in ("config/", "data/setting/",
                                                    "data/chapters/")))
              == [] and len([k for k in _tree_hash(tmp) if k == "data/state/world_rule_cards.json"]) == 1)

        print("\n[3] 上限与不静默截断")
        big = Path(tempfile.mkdtemp(prefix="nf_wrc_big_"))
        try:
            for d in ("data/setting", "config"):
                (big / d).mkdir(parents=True, exist_ok=True)
            long_name = "名" * 90
            long_ex = "条" * 600
            rules = [
                {"name": long_name, "statement": "短正文", "severity": "error"},
                {"name": "正文过长", "statement": "字" * 2001},
                {"name": "例外很多", "statement": "正文",
                 "exceptions": [{"condition": "c%d" % i, "effect": long_ex} for i in range(25)]},
                {"name": "对象很多", "statement": "正文", "scope_type": "entities",
                 "scope_entity_ids": ["e%03d" % i for i in range(120)]},
            ]
            (big / "config/world_rules.yaml").write_text(
                json.dumps({"rules": rules}, ensure_ascii=False), encoding="utf-8")
            (big / "data/setting/setting.json").write_text("{}", encoding="utf-8")
            ok, res = WRC.draft_from_sources(big, confirmed=True)
            names = [c["name"] for c in res["cards"]]
            check("规则正文超过 2000 字：不生成该条草稿",
                  "正文过长" not in names and len(res["cards"]) == 3, names)
            check("名称超过 80 字：截到 80 并记 notes",
                  any(n.startswith("名" * 80) and len(n) == 80 for n in names)
                  and any("80" in note for c in res["cards"] for note in c.get("notes") or []),
                  [(n[:5], len(n)) for n in names])
            card_many = next(c for c in res["cards"] if c["name"] == "例外很多")
            check("例外最多 20 条；每条条件/效果分开且各 ≤500 字",
                  len(card_many["exceptions"]) == 20
                  and all(len(e["condition"]) <= 500 and len(e["effect"]) <= 500
                          for e in card_many["exceptions"]),
                  (len(card_many["exceptions"]),
                   card_many["exceptions"][0].get("condition")))
            notes_all = "；".join(n for c in res["cards"] for n in c.get("notes") or [])
            check("警告写明截断（25→20、效果 600→500）",
                  "例外超过 20 条" in notes_all and "例外效果超过 500 字" in notes_all,
                  notes_all)
            card_obj = next(c for c in res["cards"] if c["name"] == "对象很多")
            check("限定对象最多 100 个并记 warning",
                  len(card_obj["scope_entity_ids"]) == 100
                  and any("100" in n for n in card_obj.get("notes") or []),
                  (len(card_obj["scope_entity_ids"]), card_obj.get("notes")))
            check("超长正文那一条有 warning 说明未生成",
                  any("正文超过 2000" in w for w in res.get("warnings") or []),
                  res.get("warnings"))
        finally:
            shutil.rmtree(big, ignore_errors=True)

        print("\n[4] 写作上下文：未确认草稿不出现，确认后才出现")
        ctx_before = WC.build_context(tmp, chapter=1)
        check("草稿未确认：不列规则卡（world_rules 为空、无 world_rules 清单行），"
              "无确认卡时回落旧规则源",
              ctx_before["context"]["world_rules"] == []
              and not any(r["section"] == "world_rules"
                          for r in ctx_before["manifest"]["fields"])
              and any(r["section"] == "world_rules_legacy"
                      for r in ctx_before["manifest"]["fields"])
              and "wr-0001" not in ctx_before["block"],
              (ctx_before["context"].get("world_rules"),
               [r["section"] for r in ctx_before["manifest"]["fields"]]))
        check("notes 说明有 4 条草稿待作者确认（未进入上下文）",
              any("4 条世界规则草稿待作者确认" in n for n in ctx_before["notes"]),
              ctx_before["notes"])

        ok, msg = WRC.confirm_card(tmp, "wr-0001")
        check("confirm_card 无 confirmed=True 拒绝", (not ok) and "确认" in str(msg), msg)
        ok, c1 = WRC.confirm_card(tmp, "wr-0001", confirmed=True)
        check("确认 wr-0001 成功（配给制）", ok and c1["status"] == "confirmed"
              and bool(c1.get("confirmed_at")), c1)
        ok, c4 = WRC.confirm_card(tmp, "wr-0002", confirmed=True)
        check("确认 wr-0002 成功（机器人执行）", ok and c4["status"] == "confirmed", c4)
        ok, c2 = WRC.discard_card(tmp, "wr-0003", confirmed=True)
        check("放弃 wr-0003 成功（夜间宵禁）", ok and c2["status"] == "discarded", c2)
        ok, msg = WRC.confirm_card(tmp, "wr-0001", confirmed=True)
        check("已确认的卡不能反悔（返回已有状态，不报错）", ok and msg["status"] == "confirmed", msg)
        ok, msg = WRC.confirm_card(tmp, "wr-0003", confirmed=True)
        check("已放弃的卡不能再确认", (not ok) and "不能再改" in str(msg), msg)
        ok, msg = WRC.confirm_card(tmp, "wr-9999", confirmed=True)
        check("不存在的卡拒绝", (not ok) and "没有这条" in str(msg), msg)

        ctx_after = WC.build_context(tmp, chapter=1)
        rules = ctx_after["context"].get("world_rules") or []
        names = [r.get("name") for r in rules]
        check("确认后 context.world_rules 只含已确认的 2 条",
              names == ["配给制", "机器人执行"], names)
        check("确认后的字段都在白名单里（manifest 有 world_rules 行、violations 为空）",
              ctx_after["manifest"]["violations"] == []
              and any(r["section"] == "world_rules" and r["field"] == "statement"
                      for r in ctx_after["manifest"]["fields"]),
              ctx_after["manifest"]["fields"][-3:])
        r0 = next(r for r in rules if r.get("name") == "配给制")
        check("确认后的例外仍是 condition/effect 两字段",
              r0["exceptions"][0] == {"condition": "战时紧急", "effect": "可临时以物易物"}, r0)
        check("block 渲染已确认规则：类别/正文/强制/例外分开写",
              "配给制" in ctx_after["block"] and "规则：货币已废除" in ctx_after["block"]
              and "条件：战时紧急；效果：可临时以物易物" in ctx_after["block"]
              and "强制方式：违反即失败（error）" in ctx_after["block"], ctx_after["block"])
        check("未确认 / 已放弃规则不出现在 block",
              "夜间宵禁" not in ctx_after["block"]
              and "全局规则示例" not in ctx_after["block"])
        check("notes 说还有 1 条草稿待确认", any("1 条世界规则草稿" in n
              for n in ctx_after["notes"]), ctx_after["notes"])
        ok, c3 = WRC.discard_card(tmp, "wr-0004", confirmed=True)
        check("放弃剩余草稿 wr-0004 成功", ok, c3)
        ctx_final = WC.build_context(tmp, chapter=1)
        check("放弃全部剩余草稿后不再提示待确认",
              not any("待作者确认" in n for n in ctx_final["notes"]), ctx_final["notes"])
        check("context.world_rules 仍为已确认的 2 条",
              [r.get("name") for r in ctx_final["context"]["world_rules"]]
              == ["配给制", "机器人执行"])

        print("\n[5] 状态列表 / 汇总 / 坏文件")
        lst = WRC.list_cards(tmp)
        check("list_cards 汇总：confirmed 2 / discarded 2 / pending 0",
              lst["summary"] == {"pending_confirmation": 0, "confirmed": 2, "discarded": 2},
              lst["summary"])
        check("list_cards ?status=confirmed 只返回 2 条",
              len(WRC.list_cards(tmp, status="confirmed")["cards"]) == 2)
        check("confirmed_cards 按 rule_order 排序",
              [c["id"] for c in WRC.confirmed_cards(tmp)] == ["wr-0001", "wr-0002"],
              [c["id"] for c in WRC.confirmed_cards(tmp)])
        WRC.cards_path(tmp).write_text("{bad", encoding="utf-8")
        try:
            WRC.list_cards(tmp)
            bad = False
        except WRC.RuleCardError:
            bad = True
        check("损坏文件抛 RuleCardError，不静默当空", bad)
        ctx_bad = WC.build_context(tmp, chapter=1)
        check("写作上下文遇损坏规则卡：不崩，notes 说明未纳入",
              ctx_bad["context"]["world_rules"] == []
              and any("世界规则卡读不出来" in n for n in ctx_bad["notes"]), ctx_bad["notes"])
        # 零写：build_context 不写规则卡
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n" + "=" * 60)
    print("  通过 %d / 失败 %d" % (len(PASS), len(FAIL)))
    for f in FAIL:
        print("    -", f)
    print("=" * 60)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
