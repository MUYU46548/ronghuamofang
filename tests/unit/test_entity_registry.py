# -*- coding: utf-8 -*-
"""实体编号注册表自检（2026-12-22，12-13 报告卡 3）。

钉住：
- 角色有原生编号 → character:<id>；没有 → 带类型 + 名称 slug + 散列，不是裸名字；
- world 的地点/势力/物品/概念/规则归类正确，字符串条目取冒号前的名字；
- config/world_rules.yaml 的规则也能用 rule:<编号> 查到；
- 裸名字、别类编号进不了 valid_ids；缺设定集不造假数据；只读不写盘。

用法：python tests/unit/test_entity_registry.py
"""
import io
import json
import shutil
import sys
import tempfile
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from utils import entity_registry as ER                             # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                          ("  -> " + str(detail)[:220]) if (detail and not cond) else ""))


def _fixture(tmp):
    setting = {
        "characters": [
            {"id": "c001", "name": "岑渡", "role": "引航员"},
            {"name": "灯枢堂主", "role": "商号主人"},
            {"id": "c002", "name": ""},
        ],
        "world": {
            "locations": [{"name": "灰闸口", "description": "退潮才露出来的旧闸"},
                          "青石镇：山道尽头的旧镇"],
            "factions": [{"id": "f001", "name": "灯枢堂"}],
            "items": ["旧钥匙：一把生了铜绿的钥匙"],
            "magic_system": [{"name": "潮汐律"}],
            "rules": [{"name": "配给制", "statement": "货币已废除"}],
        },
        "plot_fragments": [],
        "timeline": [],
    }
    (tmp / "data/setting").mkdir(parents=True)
    (tmp / "data/setting/setting.json").write_text(
        json.dumps(setting, ensure_ascii=False, indent=2), encoding="utf-8")
    (tmp / "config").mkdir()
    (tmp / "config/world_rules.yaml").write_text(
        "rules:\n  - name: 人口极少\n    statement: 执行层以机器人为准\n",
        encoding="utf-8")
    return setting


def main():
    tmp = Path(tempfile.mkdtemp(prefix="nf_entity_reg_"))
    try:
        setting = _fixture(tmp)
        print("\n[1] 角色 / world / 规则表枚举")
        before = (tmp / "data/setting/setting.json").read_bytes()
        reg = ER.load_registry(tmp)
        by_id = {e["id"]: e for e in reg["entities"]}
        check("设定集与规则表都读到", reg["exists"] and reg["sources"] == [
            "data/setting/setting.json", "config/world_rules.yaml"], reg["sources"])
        check("有原生编号的角色 → character:c001",
              by_id.get("character:c001", {}).get("name") == "岑渡"
              and by_id["character:c001"]["kind"] == "character", by_id.get("character:c001"))
        auto_chars = [e for e in reg["entities"] if e["kind"] == "character"
                      and e["name"] == "灯枢堂主"]
        check("无原生编号的角色 → 带类型/散列的稳定编号（不是裸名字）",
              len(auto_chars) == 1 and auto_chars[0]["id"].startswith("character:")
              and auto_chars[0]["id"] != "character:灯枢堂主"
              and auto_chars[0]["id"] != "灯枢堂主", auto_chars)
        check("空名字条目被跳过（不凭空造实体）", "character:c002" not in by_id)
        check("world.locations 归为 location，字符串条目只取冒号前",
              any(e["kind"] == "location" and e["name"] == "灰闸口"
                  for e in reg["entities"])
              and any(e["kind"] == "location" and e["name"] == "青石镇"
                      for e in reg["entities"]), reg["entities"])
        check("factions 原生编号 → faction:f001",
              by_id.get("faction:f001", {}).get("name") == "灯枢堂",
              by_id.get("faction:f001"))
        check("items / magic_system 归类正确",
              any(e["kind"] == "item" and e["name"] == "旧钥匙" for e in reg["entities"])
              and any(e["kind"] == "concept" and e["name"] == "潮汐律"
                      for e in reg["entities"]), reg["entities"])
        rule_names = {e["name"] for e in reg["entities"] if e["kind"] == "rule"}
        check("world.rules 与 config/world_rules.yaml 都进入 rule",
              {"配给制", "人口极少"} <= rule_names, rule_names)
        check("counts 口径与实体数一致",
              sum(reg["counts"].values()) == len(reg["entities"]), reg["counts"])

        print("\n[2] 编号校验：裸名字 / 别类编号进不去")
        valid = ER.valid_ids(tmp)
        check("valid_ids 含 character:c001", "character:c001" in valid)
        check("裸名字不是编号", "岑渡" not in valid and "灰闸口" not in valid)
        check("别类编号不存在", "location:c001" not in valid and "character:f001" not in valid)
        check("ID 可反查名称与类别",
              valid["character:c001"]["name"] == "岑渡"
              and valid["character:c001"]["kind"] == "character")

        print("\n[3] 稳定性与只读")
        reg2 = ER.load_registry(tmp)
        check("重复调用给同一组编号",
              [e["id"] for e in reg2["entities"]] == [e["id"] for e in reg["entities"]])
        check("读注册表不写 setting.json",
              (tmp / "data/setting/setting.json").read_bytes() == before)
        check("不按名字猜主角（只枚举）",
              all(set(e.keys()) == {"id", "kind", "kind_label", "name"}
                  for e in reg["entities"]), reg["entities"][:1])
        check("有 world 下的列表也能读", len(reg["entities"]) >= 8, len(reg["entities"]))

        print("\n[4] 缺来源 / 损坏 / world 列表形态")
        empty = Path(tempfile.mkdtemp(prefix="nf_entity_empty_"))
        try:
            r0 = ER.load_registry(empty)
            check("没有设定集：exists=False、空表，不是 '没有实体'",
                  r0["exists"] is False and r0["entities"] == []
                  and r0["errors"] == [], r0)
            rlist = Path(tempfile.mkdtemp(prefix="nf_entity_list_"))
            (rlist / "data/setting").mkdir(parents=True)
            (rlist / "data/setting/setting.json").write_text(json.dumps({
                "characters": [],
                "world": [
                    {"type": "角色", "name": "周砚清"},
                    {"type": "地点", "name": "灰闸口"},
                    {"type": "组织", "name": "灯枢堂"},
                    {"type": "物品", "name": "旧钥匙"},
                    {"type": "规则", "name": "配给制"},
                ],
            }, ensure_ascii=False), encoding="utf-8")
            rl = ER.load_registry(rlist)
            kinds = {e["name"]: e["kind"] for e in rl["entities"]}
            check("world 为列表时按 type 归类",
                  kinds.get("周砚清") == "character" and kinds.get("灰闸口") == "location"
                  and kinds.get("灯枢堂") == "faction" and kinds.get("旧钥匙") == "item"
                  and kinds.get("配给制") == "rule", kinds)
            (rlist / "data/setting/setting.json").write_text("{bad", encoding="utf-8")
            rbad = ER.load_registry(rlist)
            check("坏 JSON 如实报错，不编实体",
                  rbad["entities"] == [] and bool(rbad["errors"]), rbad)
        finally:
            shutil.rmtree(empty, ignore_errors=True)
            shutil.rmtree(rlist, ignore_errors=True)

        print("\n[5] 重复编号报错")
        dup = Path(tempfile.mkdtemp(prefix="nf_entity_dup_"))
        try:
            (dup / "data/setting").mkdir(parents=True)
            (dup / "data/setting/setting.json").write_text(json.dumps({
                "characters": [{"id": "c001", "name": "甲"}, {"id": "c001", "name": "乙"}],
            }, ensure_ascii=False), encoding="utf-8")
            rd = ER.load_registry(dup)
            check("重复编号只纳入第一条并报错",
                  len([e for e in rd["entities"] if e["id"] == "character:c001"]) == 1
                  and any("重复" in e for e in rd["errors"]), rd)
        finally:
            shutil.rmtree(dup, ignore_errors=True)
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
