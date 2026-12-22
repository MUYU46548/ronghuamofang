# -*- coding: utf-8 -*-
"""开卷前体检回归（2026-12-22，12-13 报告卡 6）。

钉住：
1. 六种问题原因各有一个样例能被正确判出（资料不存在 / 未认领 / 早于起点 /
   已作废 / 需要复核 / 引用了未解决的对象）；
2. 没有问题的实体不出现在结果里；
3. 体检只读：跑完整棵目录字节不变；
4. 实体类型 / 编号 / 名称 / 问题列表 / 阻断来源编号齐全；同一原因合并来源；
5. 非角色/势力（地点/物品/概念）不判“未认领”；未映射卷不判“早于起点”并写明；
6. 损坏的章后记录如实报错，不静默当健康。

用法：python tests/unit/test_volume_health.py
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

from utils import chapter_records as CR                         # noqa: E402
from utils import evidence_anchor as EA                         # noqa: E402
from utils import layered_cards as LC                           # noqa: E402
from utils import volume_health as VH                           # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                          ("  -> " + str(detail)[:240]) if (detail and not cond) else ""))


def _tree_hash(root):
    out = {}
    for p in sorted(Path(root).rglob("*")):
        if p.is_file():
            out[str(p.relative_to(root)).replace("\\", "/")] = hashlib.sha256(
                p.read_bytes()).hexdigest()
    return out


def _fixture():
    tmp = Path(tempfile.mkdtemp(prefix="nf_vhealth_"))
    for d in ("data/setting", "data/state", "data/chapters/raw"):
        (tmp / d).mkdir(parents=True, exist_ok=True)
    (tmp / "data/setting/setting.json").write_text(json.dumps({
        "characters": [
            {"id": "c001", "name": "岑渡", "role": "引航员"},
            {"id": "c002", "name": "周砚清", "role": "巡夜人"},
            {"id": "c003", "name": "沈灯", "role": "记录员"},
            {"id": "c004", "name": "老葛", "role": "守闸人"},
            {"id": "c005", "name": "已删角色", "role": "临时"},
        ],
        "world": {
            "locations": [{"id": "loc1", "name": "灰闸口"}],
            "factions": [{"id": "f001", "name": "灯枢堂"}],
            "items": [{"id": "i001", "name": "旧钥匙"}],
            "magic_system": [], "rules": [],
        },
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    t1 = "第一章\n灰闸口的灯在雨里亮着。\n"
    t2 = "第二章\n岑渡在灰闸口捡到旧钥匙。\n"
    t3 = "第三章\n老葛说关闸的人还没来。\n"
    (tmp / "data/chapters/raw/01.md").write_text(t1, encoding="utf-8")
    (tmp / "data/chapters/raw/02.md").write_text(t2, encoding="utf-8")
    (tmp / "data/chapters/raw/03.md").write_text(t3, encoding="utf-8")

    assert LC.save_planning_card(tmp, "volume", "1", premise="开卷前提",
                                 confirmed=True)[0]
    # 状态卡：c001（会出问题）、c003（健康）、c004（会判早于起点）；c002 故意不建 → 未认领
    for eid in ("character:c001", "character:c003", "character:c004", "character:c005"):
        assert LC.save_entity_state_card(tmp, "1", eid, participation_scope="本卷参与者",
                                         arc_progress=10, confirmed=True)[0]
    # 章段映射：第 2 章为起点，第 3 章也在本卷
    assert LC.set_chapter_scope(tmp, 2, volume="1", participants=[
        "character:c001", "character:c002", "character:c003",
        "location:loc1"], confirmed=True)[0]
    assert LC.set_chapter_scope(tmp, 3, volume="1", participants=[
        "character:c004"], confirmed=True)[0]

    def save_event(chapter, title, quote, related, content="事件内容"):
        ok, rec = CR.save_event(tmp, chapter=chapter, title=title, content=content,
                                quote=quote, related_entities=related, confirmed=True)
        assert ok, rec
        return rec

    q2 = "岑渡在灰闸口捡到旧钥匙。"
    q3 = "老葛说关闸的人还没来。"
    # 需要复核 + 未解决引用：c001 的事件，之后正文改了（needs_review），并手动挂一个查不到的对象
    e1 = save_event(2, "捡到钥匙", q2, ["character:c001"])
    # 已作废：c002 的事件
    e2 = save_event(2, "周砚清的旧事", q2, ["character:c002"])
    assert CR.void_record(tmp, e2["id"], "夹具：记录作废", confirmed=True)[0]
    # 早于起点：第 3 章（本卷）的事件，但证据锚定到第 1 章（早于本卷起点第 2 章）
    e3 = save_event(3, "老葛的门", q3, ["character:c004"])
    a1 = EA.make_anchor(tmp, 1, "灰闸口的灯在雨里亮着。")

    # 手工补一条越界数据：未解决引用（ghost_ref 不在注册表）+ c001 事件正文改了
    data_p = CR.records_path(tmp)
    data = json.loads(data_p.read_text(encoding="utf-8"))
    for ev in data["chapters"]["2"]["events"]:
        if ev["id"] == e1["id"]:
            ev["related_entities"] = list(ev["related_entities"]) + ["character:ghost_ref"]
    for ev in data["chapters"]["3"]["events"]:
        if ev["id"] == e3["id"]:
            ev["evidence"] = a1
    data_p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    # 改第 2 章正文 → e1（引用 c001）变成 needs_review
    (tmp / "data/chapters/raw/02.md").write_text(
        "第二章\n岑渡在灰闸口捡到旧钥匙。\n又添了一句。\n", encoding="utf-8")
    # 把 c005 从设定集删掉（它的状态卡/参与仍留在本卷）→ 资料不存在
    sp = tmp / "data/setting/setting.json"
    setting = json.loads(sp.read_text(encoding="utf-8"))
    setting["characters"] = [c for c in setting["characters"] if c.get("id") != "c005"]
    sp.write_text(json.dumps(setting, ensure_ascii=False, indent=2), encoding="utf-8")
    return tmp, {"e1": e1["id"], "e2": e2["id"], "e3": e3["id"]}


def _by_id(result):
    return {e["entity_id"]: e for e in result["entities"]}


def _reasons(entity):
    return {p["reason"] for p in entity.get("problems") or []}


def _problem(entity, reason):
    for p in entity.get("problems") or []:
        if p.get("reason") == reason:
            return p
    return {}


def main():
    tmp, ids = _fixture()
    try:
        before = _tree_hash(tmp)
        result = VH.check_volume(tmp, "1")
        check("体检只读：整棵目录字节不变", _tree_hash(tmp) == before)
        check("卷 / 起点章 / 映射章",
              result["volume"] == "1" and result["start_chapter"] == 2
              and result["mapped_chapters"] == [2, 3],
              (result.get("volume"), result.get("start_chapter"), result.get("mapped_chapters")))
        ents = _by_id(result)
        check("参与实体含状态卡 / 章段映射 / 记录引用",
              {"character:c001", "character:c002", "character:c003",
               "character:c004", "character:c005", "character:ghost_ref",
               "location:loc1"} <= set(result["participants"])
              and {"character:c001", "character:c002", "character:c004",
                   "character:c005", "character:ghost_ref"} == set(ents),
              (sorted(result["participants"]), sorted(ents)))

        print("\n[1] 六种原因各有一个样例")
        p = _problem(ents["character:c005"], "missing_source")
        check("资料不存在：c005 判出，来源编号=实体编号",
              p.get("label") == "资料不存在" and p.get("source_ids") == ["character:c005"],
              ents.get("character:c005"))
        check("资料不存在：实体类型/名称字段仍在（未知类型/空名）",
              ents["character:c005"].get("entity_type") == ""
              and ents["character:c005"].get("name") == "", ents.get("character:c005"))

        p = _problem(ents["character:c002"], "unclaimed")
        check("未认领：c002 没有本卷状态卡，来源 volume:1",
              p.get("label") == "未认领" and p.get("source_ids") == ["volume:1"],
              ents.get("character:c002"))
        check("地点不算未认领（只有角色/势力要有分卷状态卡）",
              "location:loc1" not in ents
              and "location:loc1" in result["participants"], ents.get("location:loc1"))

        p = _problem(ents["character:c004"], "before_start")
        check("早于起点：第 3 章记录锚到第 1 章，来源=记录编号",
              p.get("label") == "早于起点" and p.get("source_ids") == [ids["e3"]],
              ents.get("character:c004"))

        p = _problem(ents["character:c002"], "voided")
        check("已作废：来源=作废的记录编号",
              p.get("label") == "已作废" and p.get("source_ids") == [ids["e2"]],
              ents.get("character:c002"))

        p = _problem(ents["character:c001"], "needs_review")
        check("需要复核：c001 记录正文已变，来源=记录编号",
              p.get("label") == "需要复核" and p.get("source_ids") == [ids["e1"]],
              ents.get("character:c001"))

        p = _problem(ents["character:c001"], "unresolved_reference")
        check("引用了未解决的对象：ghost_ref 不在注册表，来源=ghost_ref",
              p.get("label") == "引用了未解决的对象"
              and p.get("source_ids") == ["character:ghost_ref"], ents.get("character:c001"))

        check("六种原因都至少在结果里出现一次",
              set(result["summary"]["by_reason"]) == set(VH.REASON_ORDER)
              and all(result["summary"]["by_reason"][r] >= 1 for r in VH.REASON_ORDER),
              result["summary"]["by_reason"])

        print("\n[2] 没问题的实体不出现 + 结构字段")
        check("健康实体 c003 不在结果里", "character:c003" not in ents, sorted(ents))
        check("summary 计数一致",
              result["summary"]["participants"] == len(result["participants"])
              and result["summary"]["entities_with_problems"] == len(result["entities"])
              and result["summary"]["healthy"] ==
              len(result["participants"]) - len(result["entities"])
              and result["summary"]["problems"] ==
              sum(len(e["problems"]) for e in result["entities"]),
              result["summary"])
        check("每条问题都有 label/message/source_ids",
              all(set(("reason", "label", "message", "source_ids")) <= set(pr)
                  for e in result["entities"] for pr in e["problems"]))
        check("每个实体都有类型/编号/名称/问题列表",
              all(set(("entity_type", "entity_type_label", "entity_id", "name", "problems"))
                  <= set(e) for e in result["entities"]))
        check("问题按固定顺序排列",
              all([pr["reason"] for pr in e["problems"]]
                  == sorted([pr["reason"] for pr in e["problems"]],
                            key=VH.REASON_ORDER.index) for e in result["entities"]))
        check("不误报：c004 只有 before_start / c003 无问题",
              _reasons(ents["character:c004"]) == {"before_start"}
              and "character:c003" not in ents, ents.get("character:c004"))

        print("\n[3] 入口 / 边界")
        vols = VH.list_volumes(tmp)
        check("list_volumes 给出可体检的卷", vols["volumes"] == ["1"] and vols["cards_exists"], vols)
        r2 = VH.check_volume(tmp, "9")
        check("不存在的卷：空结果 + notes 说明缺映射/缺规划卡",
              r2["participants"] == [] and r2["entities"] == []
              and r2["start_chapter"] is None
              and any("没有章段映射" in n for n in r2["notes"])
              and any("没有规划卡" in n for n in r2["notes"]), r2.get("notes"))
        r3 = VH.check_volume(tmp, "1", start_chapter=5)
        check("显式 start_chapter 覆盖起点（3 章记录锚 1 章仍判早于起点）",
              "before_start" in _reasons(_by_id(r3)["character:c004"]), r3.get("start_chapter"))
        try:
            VH.check_volume(tmp, "")
            bad = False
        except VH.HealthError:
            bad = True
        check("空卷编号报 HealthError", bad)
        try:
            VH.check_volume(tmp, "1", start_chapter="x")
            bad = False
        except VH.HealthError:
            bad = True
        check("非数字 start_chapter 报 HealthError", bad)

        # 损坏章后记录 → 如实报错
        save = CR.records_path(tmp).read_text(encoding="utf-8")
        CR.records_path(tmp).write_text("{bad json", encoding="utf-8")
        try:
            VH.check_volume(tmp, "1")
            bad = False
        except VH.HealthError:
            bad = True
        check("损坏章后记录报 HealthError，不静默当健康", bad)
        CR.records_path(tmp).write_text(save, encoding="utf-8")

        print("\n[4] 无分层状态卡 / 无设定集 时如实说明")
        empty = Path(tempfile.mkdtemp(prefix="nf_vhealth_empty_"))
        try:
            r0 = VH.check_volume(empty, "1")
            check("空工作区：空结果 + notes 说明缺状态卡/缺注册表/缺映射",
                  r0["participants"] == [] and r0["entities"] == []
                  and any("分层状态卡" in n for n in r0["notes"])
                  and any("实体注册表" in n for n in r0["notes"])
                  and any("没有章段映射" in n for n in r0["notes"]), r0.get("notes"))
        finally:
            shutil.rmtree(empty, ignore_errors=True)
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
