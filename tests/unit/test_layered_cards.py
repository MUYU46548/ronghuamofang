# -*- coding: utf-8 -*-
"""分层状态卡数据层回归（2026-12-22，12-13 报告卡 5）。

钉住：
- 规划卡字段上限（premise 1000 / major_conflict 2000 / 转折点≤20 /
  start_state·end_state 2000 / continuity_notes 只给篇和场景）；
- 卷→篇→场景的层级必须成立，不能改父级；
- 角色/势力分卷状态卡的字段上限、arc_progress 0–100、
  只认已有角色/势力编号、未传字段沿用旧值；
- 所有写入口必须 confirmed=True；新建文件 `data/state/layered_cards.json`，
  不写其他文件；缺文件/坏文件行为明确。

用法：python tests/unit/test_layered_cards.py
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

from utils import layered_cards as LC                         # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                          ("  -> " + str(detail)[:220]) if (detail and not cond) else ""))


def _fixture():
    tmp = Path(tempfile.mkdtemp(prefix="nf_layered_cards_"))
    (tmp / "data/setting").mkdir(parents=True)
    (tmp / "data/state").mkdir(parents=True)
    (tmp / "data/setting/setting.json").write_text(json.dumps({
        "characters": [
            {"id": "c001", "name": "岑渡", "role": "引航员",
             "traits": ["寡言"], "source": "materials/raw/a.md", "locked": True},
            {"id": "c002", "name": "周砚清", "role": "巡夜人",
             "traits": ["谨慎"], "source": "materials/raw/b.md"},
        ],
        "world": {
            "locations": [{"id": "loc1", "name": "灰闸口",
                           "description": "退潮才露出来的旧闸"}],
            "factions": [{"id": "f001", "name": "灯枢堂", "description": "旧商号"}],
            "items": [{"id": "i001", "name": "旧钥匙", "description": "铜绿钥匙"}],
            "magic_system": [], "rules": [],
        },
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    return tmp


def _ok(res):
    return isinstance(res, tuple) and res[0] is True


def main():
    tmp = _fixture()
    try:
        print("\n[1] 规划卡：卷 / 篇 / 场景 + 字段上限")
        ok, vol = LC.save_planning_card(
            tmp, "volume", "1", premise="船队被困在灰闸口。",
            major_conflict="旧钥匙归谁。",
            key_turning_points=["岑渡捡到钥匙", "周砚清上门"],
            start_state="灯还亮着", end_state="钥匙被收进衣袋",
            confirmed=True)
        check("建卷卡成功", ok and vol.get("id") == "1", vol)
        check("卷卡字段按白名单原名保存",
              vol.get("premise") == "船队被困在灰闸口。"
              and vol.get("key_turning_points") == ["岑渡捡到钥匙", "周砚清上门"]
              and vol.get("start_state") == "灯还亮着"
              and vol.get("end_state") == "钥匙被收进衣袋", vol)
        check("卷卡存内部 updated_at/id（不进上下文）",
              "updated_at" in vol and vol.get("id") == "1")

        ok, msg = LC.save_planning_card(tmp, "volume", "2",
                                        continuity_notes="卷不写连续性备注",
                                        confirmed=True)
        check("卷卡不接受 continuity_notes", (not ok) and "连续性备注" in str(msg), msg)
        ok, msg = LC.save_planning_card(tmp, "volume", "2", premise="前" * 1001,
                                        confirmed=True)
        check("premise 超 1000 字拒", (not ok) and "1000" in str(msg), msg)
        ok, msg = LC.save_planning_card(tmp, "volume", "2", major_conflict="冲" * 2001,
                                        confirmed=True)
        check("major_conflict 超 2000 字拒", (not ok) and "2000" in str(msg), msg)
        ok, msg = LC.save_planning_card(tmp, "volume", "2", start_state="始" * 2001,
                                        confirmed=True)
        check("start_state 超 2000 字拒", (not ok) and "2000" in str(msg), msg)
        ok, msg = LC.save_planning_card(tmp, "volume", "2", end_state="终" * 2001,
                                        confirmed=True)
        check("end_state 超 2000 字拒", (not ok) and "2000" in str(msg), msg)
        ok, msg = LC.save_planning_card(tmp, "volume", "2",
                                        key_turning_points=["点%d" % i for i in range(21)],
                                        confirmed=True)
        check("关键转折点 21 条拒", (not ok) and "20" in str(msg), msg)
        ok, msg = LC.save_planning_card(tmp, "volume", "2", premise="前提",
                                        confirmed=False)
        check("无 confirmed=True 拒", (not ok) and "确认" in str(msg), msg)
        check("未确认写入不落盘（2 号卷不存在）",
              "2" not in LC.load_cards(tmp)["planning"]["volume"])

        ok, msg = LC.save_planning_card(tmp, "part", "p1", volume="1",
                                        premise="篇前提",
                                        continuity_notes="接上卷末的雨夜",
                                        key_turning_points=["第一次交锋"],
                                        start_state="暗线未收", end_state="钥匙换手",
                                        confirmed=True)
        check("篇卡必须挂已有卷，成功建卡",
              ok and msg.get("volume") == "1" and msg.get("continuity_notes") == "接上卷末的雨夜",
              msg)
        ok, msg = LC.save_planning_card(tmp, "part", "p2", confirmed=True)
        check("篇卡缺所属卷拒", (not ok) and "所属卷" in str(msg), msg)
        ok, msg = LC.save_planning_card(tmp, "part", "p3", volume="no-vol",
                                        confirmed=True)
        check("篇卡挂不存在卷拒", (not ok) and "没有这张卷卡" in str(msg), msg)
        ok, msg = LC.save_planning_card(tmp, "scene", "s1", volume="1", part="p1",
                                        key_turning_points=["场景转折"],
                                        end_state="场景收束", confirmed=True)
        check("篇下场景卡成功", ok and msg.get("volume") == "1"
              and msg.get("part") == "p1", msg)
        ok, msg = LC.save_planning_card(tmp, "scene", "s2", volume="1", part="p2",
                                        confirmed=True)
        check("场景挂不存在篇拒", (not ok) and "没有这张篇卡" in str(msg), msg)
        ok, msg = LC.save_planning_card(tmp, "part", "p1", volume="other",
                                        confirmed=True)
        check("已有篇卡不能改所属卷", (not ok) and "不能改所属卷" in str(msg), msg)

        ok, upd = LC.save_planning_card(tmp, "volume", "1",
                                        premise="改后的前提", confirmed=True)
        check("未传字段沿用旧值（增量填写）",
              ok and upd.get("premise") == "改后的前提"
              and upd.get("major_conflict") == "旧钥匙归谁。"
              and upd.get("key_turning_points") == ["岑渡捡到钥匙", "周砚清上门"], upd)
        # 卷卡缺 continuity_notes 是设计
        cards = LC.load_cards(tmp)
        check("load_cards 层级/路径正确",
              cards["exists"] and set(cards["planning"]["volume"]) == {"1"}
              and set(cards["planning"]["part"]) == {"p1"}
              and set(cards["planning"]["scene"]) == {"s1"}, cards.get("planning"))

        print("\n[2] 角色 / 势力分卷状态卡")
        ok, sc = LC.save_entity_state_card(
            tmp, "1", "character:c001",
            participation_scope="本卷主角", current_goal="找回被抢走的钥匙",
            start_state="警觉", planned_end_state="交出钥匙",
            arc_progress=35, psychological_state="警惕但克制",
            public_state="平静", hidden_state="知道钥匙上的灰线",
            confirmed=True)
        check("角色分卷状态卡成功",
              ok and sc.get("arc_progress") == 35 and sc.get("volume") == "1"
              and sc.get("entity_id") == "character:c001"
              and sc.get("current_goal") == "找回被抢走的钥匙", sc)
        ok, msg = LC.save_entity_state_card(tmp, "1", "faction:f001",
                                            participation_scope="本卷背景势力",
                                            arc_progress=10, confirmed=True)
        check("势力也能建分卷状态卡", ok and msg.get("kind") == "faction", msg)
        ok, msg = LC.save_entity_state_card(tmp, "1", "location:loc1",
                                            confirmed=True)
        check("地点不能建分卷状态卡", (not ok) and "角色或势力" in str(msg), msg)
        ok, msg = LC.save_entity_state_card(tmp, "1", "岑渡", confirmed=True)
        check("填名字而不是编号拒", (not ok) and "不是已有实体编号" in str(msg), msg)
        ok, msg = LC.save_entity_state_card(tmp, "1", "character:c001",
                                            arc_progress=101, confirmed=True)
        check("arc_progress >100 拒", (not ok) and "0–100" in str(msg), msg)
        ok, msg = LC.save_entity_state_card(tmp, "1", "character:c001",
                                            arc_progress=-1, confirmed=True)
        check("arc_progress <0 拒", (not ok) and "0–100" in str(msg), msg)
        ok, msg = LC.save_entity_state_card(tmp, "1", "character:c001",
                                            arc_progress=True, confirmed=True)
        check("arc_progress 布尔拒", (not ok), msg)
        ok, msg = LC.save_entity_state_card(tmp, "1", "character:c001",
                                            current_goal="目" * 1001, confirmed=True)
        check("current_goal 超 1000 拒", (not ok) and "1000" in str(msg), msg)
        ok, msg = LC.save_entity_state_card(tmp, "1", "character:c001",
                                            psychological_state="心" * 1001,
                                            confirmed=True)
        check("psychological_state 超 1000 拒", (not ok) and "1000" in str(msg), msg)
        ok, msg = LC.save_entity_state_card(tmp, "1", "character:c001",
                                            start_state="始" * 2001, confirmed=True)
        check("状态卡 start_state 超 2000 拒", (not ok) and "2000" in str(msg), msg)
        ok, msg = LC.save_entity_state_card(tmp, "1", "character:c001",
                                            start_state="警觉", confirmed=False)
        check("状态卡无 confirmed=True 拒", (not ok) and "确认" in str(msg), msg)
        ok, sc2 = LC.save_entity_state_card(tmp, "1", "character:c001",
                                            arc_progress=40, confirmed=True)
        check("未传字段沿用旧值",
              ok and sc2.get("arc_progress") == 40
              and sc2.get("current_goal") == "找回被抢走的钥匙"
              and sc2.get("hidden_state") == "知道钥匙上的灰线", sc2)
        ok, msg = LC.save_entity_state_card(tmp, "2", "character:c002",
                                            participation_scope="下一卷才登场",
                                            confirmed=True)
        check("可按卷分别建档（卷 2 独立）", ok, msg)
        cards = LC.load_cards(tmp)
        check("entity_states.volume 有两卷",
              set(cards["entity_states"]["volume"]) == {"1", "2"}
              and set(cards["entity_states"]["volume"]["1"]) == {
                  "character:c001", "faction:f001"}, cards["entity_states"])

        print("\n[3] 章段映射 chapter_scopes")
        ok, entry = LC.set_chapter_scope(
            tmp, 2, volume="1", part="p1", scene="s1",
            participants=["character:c001", "item:i001"], confirmed=True)
        check("设第 2 章当前段 + 参与实体",
              ok and entry.get("volume") == "1" and entry.get("part") == "p1"
              and entry.get("scene") == "s1"
              and entry.get("participants") == ["character:c001", "item:i001"], entry)
        ok, msg = LC.set_chapter_scope(tmp, 2, participants=["岑渡"], confirmed=True)
        check("participants 填名字拒", (not ok) and "不是已有实体编号" in str(msg), msg)
        ok, msg = LC.set_chapter_scope(tmp, 2, volume="1", confirmed=False)
        check("章段映射无 confirmed=True 拒", (not ok) and "确认" in str(msg), msg)
        ok, msg = LC.set_chapter_scope(tmp, 0, volume="1", confirmed=True)
        check("章号 0 拒", (not ok) and "章号" in str(msg), msg)
        cards = LC.load_cards(tmp)
        check("chapter_scopes 按章号保存",
              cards["chapter_scopes"]["2"]["scene"] == "s1"
              and cards["chapter_scopes"]["2"]["participants"] == [
                  "character:c001", "item:i001"], cards["chapter_scopes"])

        print("\n[4] 空文件 / 坏文件 / 独立数据文件")
        empty = Path(tempfile.mkdtemp(prefix="nf_layered_empty_"))
        try:
            e = LC.load_cards(empty)
            check("缺文件：exists=False + 空壳，不编卡",
                  e.get("exists") is False and e["planning"]["volume"] == {}
                  and e["entity_states"]["volume"] == {} and e["chapter_scopes"] == {},
                  e)
        finally:
            shutil.rmtree(empty, ignore_errors=True)
        check("只写独立分层状态卡文件",
              LC.cards_path(tmp).is_file()
              and LC.cards_path(tmp).resolve().name == "layered_cards.json")
        data = json.loads(LC.cards_path(tmp).read_text(encoding="utf-8"))
        check("存储字段含内部 volume/part/entity_id 等（供上下文过滤）",
              data["planning"]["part"]["p1"].get("volume") == "1"
              and data["entity_states"]["volume"]["1"]["character:c001"].get("entity_id")
              == "character:c001")
        LC.cards_path(tmp).write_text("{bad json", encoding="utf-8")
        try:
            LC.load_cards(tmp)
            bad = False
        except LC.LayeredCardError:
            bad = True
        check("损坏文件抛 LayeredCardError，不静默当空", bad)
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
