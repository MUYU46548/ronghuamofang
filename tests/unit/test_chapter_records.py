# -*- coding: utf-8 -*-
"""章后记录（12-13 报告卡 3）回归（2026-12-22）。

钉住：
1. 只有作者确认（confirmed=True）的入口能写；无确认调用不写盘；
2. 事件 / 章报告 / 状态变化三类都带卡 1 的六项锚点，引文必须回当前章逐字命中；
3. 相关实体只认 entity_registry 的带类型编号，裸名字 / 别类编号拒绝；
4. 同一章第二份报告 report_version 递增、previous_report_id 指上一份；
   遗留问题最多 50 条；
5. 三类状态变化各有实体类别约束（心理=角色；关系=两个角色；
   归属=物品 + 角色/势力前后归属）；
6. 正文改了旧记录不改，只标 needs_review；作废必须写原因且不改原记录；
7. 没有改标题/正文/关联实体的入口，零模型调用。

用法：python tests/unit/test_chapter_records.py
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

from utils import chapter_records as CR                            # noqa: E402
from utils import evidence_anchor as EA                            # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                          ("  -> " + str(detail)[:240]) if (detail and not cond) else ""))


def _bytes(tmp):
    return (tmp / CR.RECORDS_REL).read_bytes()


def _fixture(tmp):
    text1 = "第一章\n岑渡在灰闸口捡到旧钥匙。\n他把钥匙收进衣袋。\n"
    text2 = "第二章\n周砚清在灯枢堂门口等他。\n"
    for d in ("data/setting", "data/chapters/raw", "data/state"):
        (tmp / d).mkdir(parents=True, exist_ok=True)
    (tmp / "data/setting/setting.json").write_text(json.dumps({
        "characters": [
            {"id": "c001", "name": "岑渡", "role": "引航员"},
            {"id": "c002", "name": "周砚清", "role": "巡夜人"},
        ],
        "world": {
            "locations": [{"id": "loc1", "name": "灰闸口"}],
            "items": [{"id": "i001", "name": "旧钥匙"}],
            "factions": [{"id": "f001", "name": "灯枢堂"}],
            "magic_system": [],
            "rules": [],
        },
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    (tmp / "data/chapters/raw/01.md").write_text(text1, encoding="utf-8")
    (tmp / "data/chapters/raw/02.md").write_text(text2, encoding="utf-8")
    return text1, text2


def _event_ok(tmp, chapter=1, quote="岑渡在灰闸口捡到旧钥匙。",
              related=None, title="捡到钥匙", content="岑渡在灰闸口捡到一把旧钥匙。"):
    return CR.save_event(tmp, chapter=chapter, title=title, content=content,
                         quote=quote, related_entities=related,
                         confirmed=True)


def main():
    tmp = Path(tempfile.mkdtemp(prefix="nf_chapter_records_"))
    text1, text2 = "第一章\n岑渡在灰闸口捡到旧钥匙。\n", ""
    try:
        text1, text2 = _fixture(tmp)
        q1 = "岑渡在灰闸口捡到旧钥匙。"
        q2 = "他把钥匙收进衣袋。"
        q3 = "周砚清在灯枢堂门口等他。"
        q_50 = ["遗留问题 %02d" % i for i in range(1, 51)]

        print("\n[1] 作者确认 / 输入校验：拒绝路径不写盘")
        ok, msg = CR.save_event(tmp, chapter=1, title="t", content="c", quote=q1)
        check("不传 confirmed=True 拒绝", (not ok) and "确认" in str(msg), msg)
        ok, msg = CR.save_event(tmp, chapter=1, title="t", content="c", quote=q1,
                                confirmed=False)
        check("confirmed=False 拒绝", (not ok) and "确认" in str(msg), msg)
        check("无确认调用后没有创建记录文件", not CR.records_path(tmp).exists())
        ok, msg = CR.save_event(tmp, chapter=1, title="", content="c", quote=q1,
                                confirmed=True)
        check("空事件标题拒绝", (not ok) and "标题" in str(msg), msg)
        ok, msg = CR.save_event(tmp, chapter=1, title="t", content="c", quote="",
                                confirmed=True)
        check("空原文引文拒绝", (not ok) and "引文" in str(msg), msg)
        ok, msg = CR.save_event(tmp, chapter=1, title="t", content="c", quote="编造的句子",
                                confirmed=True)
        check("引文回正文找不到拒绝", (not ok) and "找不到" in str(msg), msg)
        ok, msg = _event_ok(tmp, related=["岑渡"])
        check("相关实体填裸名字拒绝", (not ok) and "不是已有实体编号" in str(msg), msg)
        ok, msg = _event_ok(tmp, related=["location:c001"])
        check("相关实体填别类编号拒绝", (not ok), msg)
        ok, msg = _event_ok(tmp, related="character:c001")
        check("相关实体不是列表拒绝", (not ok) and "列表" in str(msg), msg)
        ok, msg = _event_ok(tmp, chapter=0)
        check("非法章号拒绝", (not ok) and "章号" in str(msg), msg)
        check("拒绝路径后没有记录文件", not CR.records_path(tmp).exists())

        print("\n[2] 事件：六项锚点 + 相关实体编号")
        ok, ev1 = _event_ok(tmp, related=[
            "character:c001", "item:i001", "location:loc1", "character:c001"])
        check("保存事件成功", ok, ev1)
        ev_id = ev1.get("id") if isinstance(ev1, dict) else ""
        check("事件编号 ev-0001 / 章号 1",
              isinstance(ev1, dict) and ev_id == "ev-0001" and ev1.get("chapter") == 1, ev1)
        anch = ev1.get("evidence") or {}
        check("事件带六项锚点",
              set(EA.ANCHOR_FIELDS) <= set(anch), anch)
        check("引文按当前章字符下标切片命中",
              anch.get("start") == text1.find(q1)
              and text1[anch["start"]:anch["start"] + len(anch["quote"])] == q1, anch)
        check("相关实体列表（重复编号去重）",
              ev1.get("related_entities") == ["character:c001", "item:i001", "location:loc1"],
              ev1.get("related_entities"))
        check("刚保存时 needs_review=False / 未作废",
              ev1.get("needs_review") is False and ev1.get("is_voided") is False, ev1)
        check("记录文件已创建且结构正确",
              CR.records_path(tmp).is_file()
              and json.loads(CR.records_path(tmp).read_text(encoding="utf-8"))["schema"] == 1)
        state_disk = json.loads(CR.records_path(tmp).read_text(encoding="utf-8"))
        check("落盘事件字段齐",
              set(["id", "chapter", "title", "content", "evidence", "related_entities",
                   "voided", "created_at"]) <= set(
                  state_disk["chapters"]["1"]["events"][0]), state_disk["chapters"]["1"]["events"][0])

        ok, ev2 = CR.save_event(tmp, chapter=2, title="门口等候", content="周砚清在门口等。",
                                quote=q3, related_entities=["character:c002"],
                                confirmed=True)
        check("第二章事件保存成功，编号递增", ok and ev2.get("id") == "ev-0002", ev2)

        print("\n[3] 章报告：版本号递增 / 上一版 / 最多 50 条遗留问题")
        ok, rp1 = CR.save_report(
            tmp, chapter=1, summary="岑渡捡到钥匙。",
            issues=["钥匙来路不明", "灰闸口是谁的"],
            quote=q1, related_entities=["character:c001", "item:i001"], confirmed=True)
        check("第一份报告 report_version=1 / previous_report_id=None",
              ok and rp1.get("report_version") == 1
              and rp1.get("previous_report_id") is None, rp1)
        check("第一份报告 id=rp-0001", rp1.get("id") == "rp-0001", rp1.get("id"))
        ok, rp2 = CR.save_report(
            tmp, chapter=1, summary="钥匙被收进衣袋。",
            issues=[], quote=q2, related_entities=["item:i001"], confirmed=True)
        check("第二份报告 report_version=2 / 指向上一份",
              ok and rp2.get("report_version") == 2
              and rp2.get("previous_report_id") == rp1.get("id"), rp2)
        view1 = CR.get_chapter_records(tmp, 1)
        reps = view1["reports"]
        check("旧报告仍在且版本为 1（不覆盖）",
              len(reps) == 2 and reps[0]["id"] == "rp-0001"
              and reps[0]["report_version"] == 1 and reps[1]["previous_report_id"] == "rp-0001",
              [(r["id"], r["report_version"], r["previous_report_id"]) for r in reps])
        ok, msg = CR.save_report(tmp, chapter=1, summary="太多问题",
                                 issues=["x"] * 51, quote=q1, confirmed=True)
        check("遗留问题 51 条拒绝", (not ok) and "最多 50" in str(msg), msg)
        check("拒绝后报告数仍是 2、下一版仍为 3",
              len(CR.get_chapter_records(tmp, 1)["reports"]) == 2)
        ok, rp3 = CR.save_report(tmp, chapter=1, summary="问题刚好 50 条",
                                 issues=q_50, quote=q2, confirmed=True)
        check("遗留问题恰 50 条接受（版本 3）",
              ok and rp3.get("report_version") == 3
              and rp3.get("previous_report_id") == rp2.get("id")
              and len(rp3.get("issues") or []) == 50, rp3.get("report_version"))
        ok, msg = CR.save_report(tmp, chapter=1, summary="坏实体", quote=q1,
                                 related_entities=["岑渡"], confirmed=True)
        check("报告的相关实体填名字拒绝", (not ok) and "不是已有实体编号" in str(msg), msg)
        ok, msg = CR.save_report(tmp, chapter=1, summary="空引文", quote=" ",
                                 confirmed=True)
        check("报告空引文拒绝", (not ok), msg)

        print("\n[4] 状态变化：三类实体约束")
        ok, msg = CR.save_state_change(
            tmp, chapter=1, kind="mental", subject_id="岑渡", quote=q1,
            from_value="平静", to_value="警觉", confirmed=True)
        check("心理状态填裸名字拒绝", (not ok), msg)
        ok, msg = CR.save_state_change(
            tmp, chapter=1, kind="mental", subject_id="location:loc1", quote=q1,
            from_value="平静", to_value="警觉", confirmed=True)
        check("心理状态填别类编号拒绝", (not ok), msg)
        ok, msg = CR.save_state_change(
            tmp, chapter=1, kind="mental", subject_id="character:c001", quote=q1,
            from_value="平静", to_value="平静", confirmed=True)
        check("心理状态 from==to 拒绝", (not ok), msg)
        ok, msg = CR.save_state_change(
            tmp, chapter=1, kind="mental", subject_id="character:c001", quote=q1,
            object_id="character:c002", from_value="平静", to_value="警觉",
            confirmed=True)
        check("心理状态乱填第二个实体拒绝", (not ok), msg)
        ok, sc_mental = CR.save_state_change(
            tmp, chapter=1, kind="人物心理状态", subject_id="character:c001", quote=q1,
            from_value="平静", to_value="警觉", confirmed=True)
        check("心理状态保存成功（中文类别也认）",
              ok and sc_mental.get("id") == "sc-0001"
              and sc_mental.get("kind") == "mental"
              and sc_mental.get("kind_label") == "人物心理状态"
              and sc_mental.get("subject_id") == "character:c001"
              and sc_mental.get("object_id") is None
              and sc_mental.get("from") == "平静" and sc_mental.get("to") == "警觉", sc_mental)
        ok, msg = CR.save_state_change(
            tmp, chapter=2, kind="relationship", subject_id="character:c001",
            object_id="character:c001", quote=q3, from_value="信任", to_value="戒备",
            confirmed=True)
        check("人物关系同一人拒绝", (not ok), msg)
        ok, msg = CR.save_state_change(
            tmp, chapter=2, kind="relationship", subject_id="character:c001",
            object_id="item:i001", quote=q3, from_value="信任", to_value="戒备",
            confirmed=True)
        check("人物关系的另一个实体不是角色拒绝", (not ok), msg)
        ok, sc_rel = CR.save_state_change(
            tmp, chapter=2, kind="relationship", subject_id="character:c001",
            object_id="character:c002", quote=q3, from_value="信任", to_value="戒备",
            confirmed=True)
        check("人物关系保存成功",
              ok and sc_rel.get("id") == "sc-0002"
              and sc_rel.get("subject_id") == "character:c001"
              and sc_rel.get("object_id") == "character:c002"
              and sc_rel.get("from") == "信任" and sc_rel.get("to") == "戒备", sc_rel)
        ok, msg = CR.save_state_change(
            tmp, chapter=1, kind="ownership", subject_id="character:c001", quote=q2,
            from_value="character:c001", to_value="character:c002", confirmed=True)
        check("物品归属主体不是物品拒绝", (not ok), msg)
        ok, msg = CR.save_state_change(
            tmp, chapter=1, kind="ownership", subject_id="item:i001", quote=q2,
            from_value="岑渡", to_value="character:c002", confirmed=True)
        check("物品归属填名字拒绝", (not ok), msg)
        ok, msg = CR.save_state_change(
            tmp, chapter=1, kind="ownership", subject_id="item:i001", quote=q2,
            from_value="location:loc1", to_value="character:c002", confirmed=True)
        check("物品归属的归属方不是角色/势力拒绝", (not ok), msg)
        ok, msg = CR.save_state_change(
            tmp, chapter=1, kind="ownership", subject_id="item:i001", quote=q2,
            from_value="", to_value="", confirmed=True)
        check("物品归属前后都空拒绝", (not ok), msg)
        ok, msg = CR.save_state_change(
            tmp, chapter=1, kind="ownership", subject_id="item:i001", quote=q2,
            from_value="character:c001", to_value="character:c001", confirmed=True)
        check("物品归属前后相同拒绝", (not ok), msg)
        ok, msg = CR.save_state_change(
            tmp, chapter=1, kind="ownership", subject_id="item:i001", quote=q2,
            object_id="character:c002", from_value="character:c001",
            to_value="character:c002", confirmed=True)
        check("物品归属乱填 object_id 拒绝", (not ok), msg)
        ok, sc_own = CR.save_state_change(
            tmp, chapter=1, kind="ownership", subject_id="item:i001", quote=q2,
            from_value="character:c001", to_value="character:c002", confirmed=True)
        check("物品归属保存成功",
              ok and sc_own.get("id") == "sc-0003"
              and sc_own.get("subject_id") == "item:i001"
              and sc_own.get("from") == "character:c001"
              and sc_own.get("to") == "character:c002", sc_own)
        ok, msg = CR.save_state_change(
            tmp, chapter=1, kind="nope", subject_id="character:c001", quote=q1,
            from_value="a", to_value="b", confirmed=True)
        check("未知状态类别拒绝", (not ok), msg)
        ok, msg = CR.save_state_change(
            tmp, chapter=1, kind="mental", subject_id="character:c001", quote=q1,
            from_value="平静", to_value="警觉")
        check("状态变化无确认拒绝", (not ok) and "确认" in str(msg), msg)

        print("\n[5] 正文改动：旧记录原样保留，只标 needs_review；读不写盘")
        all_before = CR.get_chapter_records(tmp, 1)
        check("改正文前第 1 章记录全为 needs_review=False",
              all(not r.get("needs_review")
                  for k in ("events", "reports", "state_changes")
                  for r in all_before[k]), all_before["summary"])
        engine_before = _bytes(tmp)
        orig_anchor = all_before["events"][0]["evidence"]
        new_text1 = text1 + "新增的一句。\n"
        (tmp / "data/chapters/raw/01.md").write_text(new_text1, encoding="utf-8")
        after = CR.get_chapter_records(tmp, 1)
        after2 = CR.get_chapter_records(tmp, 2)
        check("第 1 章全部旧记录 needs_review=True",
              all(r.get("needs_review")
                  for k in ("events", "reports", "state_changes")
                  for r in after[k]), after["summary"])
        check("第 2 章记录不受第 1 章改动影响",
              all(not r.get("needs_review")
                  for k in ("events", "reports", "state_changes")
                  for r in after2[k]), after2["summary"])
        check("旧锚点/引文原样保留",
              after["events"][0]["evidence"] == orig_anchor
              and after["events"][0]["evidence"]["quote"] == q1, after["events"][0]["evidence"])
        check("读章后记录不写盘（字节不变）", _bytes(tmp) == engine_before)
        check("summary.needs_review 计数与记录一致",
              after["summary"]["needs_review"] ==
              sum(1 for k in ("events", "reports", "state_changes")
                  for r in after[k] if r.get("needs_review")), after["summary"])

        print("\n[6] 作废：必须写原因、不改原记录；无改/删入口")
        before_void = _bytes(tmp)
        ok, msg = CR.void_record(tmp, ev_id, "原句抄错了")
        check("无确认作废拒绝", (not ok) and "确认" in str(msg), msg)
        ok, msg = CR.void_record(tmp, ev_id, "  ", confirmed=True)
        check("空原因拒", (not ok) and "原因" in str(msg), msg)
        ok, msg = CR.void_record(tmp, "ev-9999", "不存在", confirmed=True)
        check("不存在记录拒", (not ok), msg)
        pre_ev = CR.get_record(tmp, ev_id)
        ok, voided = CR.void_record(tmp, ev_id, "原句抄错了", confirmed=True)
        check("写原因作废成功", ok and voided.get("is_voided") is True, voided)
        check("作废不改标题/正文/关联实体/证据锚点",
              voided.get("title") == pre_ev.get("title")
              and voided.get("content") == pre_ev.get("content")
              and voided.get("related_entities") == pre_ev.get("related_entities")
              and voided.get("evidence") == pre_ev.get("evidence")
              and (voided.get("voided") or {}).get("reason") == "原句抄错了", voided)
        check("作废后 needs_review=False（不再算待复核）",
              voided.get("needs_review") is False
              and (voided.get("evidence_review") or {}).get("status") == "voided", voided)
        ok, msg = CR.void_record(tmp, ev_id, "再作废一次", confirmed=True)
        check("重复作废拒绝", (not ok) and "已经作废" in str(msg), msg)
        check("作废后有写入（记录文件字节变了）", _bytes(tmp) != before_void)
        names = ["update_event", "update_report", "update_state_change",
                 "edit_event", "edit_record", "delete_event", "delete_record"]
        check("没有改/删记录入口", all(not hasattr(CR, n) for n in names))
        ok, msg = CR.save_report(tmp, chapter=1, summary="无确认", quote=q1)
        check("报告无确认拒绝", (not ok) and "确认" in str(msg), msg)
        ok, msg = CR.save_state_change(
            tmp, chapter=1, kind="mental", subject_id="character:c001",
            quote=q1, from_value="a", to_value="b")
        check("状态变化无确认拒绝", (not ok) and "确认" in str(msg), msg)

        print("\n[7] 汇总 / 单章 / 全量读取 / 损坏账本")
        lst = CR.list_chapters(tmp)
        check("有记录的章按数值排序：1、2",
              [x["chapter"] for x in lst["chapters"]] == [1, 2], lst["chapters"])
        check("总汇总与各章加总一致",
              lst["summary"]["events"] == 2 and lst["summary"]["reports"] == 3
              and lst["summary"]["state_changes"] == 3, lst["summary"])
        check("作废总数计入汇总", lst["summary"]["voided"] == 1, lst["summary"])
        empty = CR.get_chapter_records(tmp, 99)
        check("没有记录的章返回空数组，不报错",
              empty["events"] == [] and empty["reports"] == []
              and empty["state_changes"] == [] and empty["summary"]["events"] == 0, empty)
        try:
            CR.get_chapter_records(tmp, 0)
            bad = False
        except CR.RecordError:
            bad = True
        check("非法章号抛 RecordError", bad)
        one = CR.get_record(tmp, "rp-0002")
        check("按 id 读取单条报告（含版本与上一版）",
              isinstance(one, dict) and one.get("report_version") == 2
              and one.get("previous_report_id") == "rp-0001", one)
        check("不存在的 id 返回 None", CR.get_record(tmp, "rp-9999") is None)
        data = json.loads(CR.records_path(tmp).read_text(encoding="utf-8"))
        check("落盘 schema / chapters 结构",
              data.get("schema") == 1 and set(data.get("chapters", {})) >= {"1", "2"})
        CR.records_path(tmp).write_text("{bad json", encoding="utf-8")
        try:
            CR.list_chapters(tmp)
            bad = False
        except CR.RecordError:
            bad = True
        check("损坏记录文件报错，不静默当空", bad)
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
