# -*- coding: utf-8 -*-
"""写作上下文白名单组装回归（2026-12-22，12-13 报告卡 5）。

钉住：
1. 白名单：manifest 每个字段都在该 section 白名单里，violations 为空；
2. 未参与本段的实体（档案 / 分卷状态）不出现在 context / manifest / block；
3. 只带当前段三层规划卡 + 参与实体的分卷状态 + 本章之前的事实；
4. 当前卷未收回的伏笔与所有超期伏笔的标题/内容出现；已收回/已放弃/他卷未超期不出现；
5. preceding 是上一章当前最高层的真实原文，不是当前章/摘要；
6. 内部字段（id/source/locked/updated_at/entity_id/chapter_scopes 等）不进 block；
7. 只读（目录字节不变）；参数可覆盖参与实体；无章段映射时可从大纲推断；
8. CLI `writing_context.py --chapter 2 --json` 零模型输出完整结果。

用法：python tests/unit/test_writing_context.py
"""
import hashlib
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

from utils import foreshadow_ledger as FL                         # noqa: E402
from utils import layered_cards as LC                            # noqa: E402
from utils import story_state as SS                              # noqa: E402
from utils import writing_context as W                           # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                          ("  -> " + str(detail)[:260]) if (detail and not cond) else ""))


def _tree_hash(root):
    out = {}
    for p in sorted(Path(root).rglob("*")):
        if p.is_file():
            out[str(p.relative_to(root)).replace("\\", "/")] = hashlib.sha256(
                p.read_bytes()).hexdigest()
    return out


def _fixture():
    tmp = Path(tempfile.mkdtemp(prefix="nf_wctx_"))
    for d in ("data/setting", "data/state", "data/chapters/raw",
              "data/chapters/refined", "data/outline/chapters"):
        (tmp / d).mkdir(parents=True, exist_ok=True)
    setting = {
        "characters": [
            {"id": "c001", "name": "岑渡", "role": "引航员",
             "traits": ["寡言", "记路"], "abilities": ["读潮"],
             "relations": ["灯枢堂（雇主）"], "snippet": "认得每一道暗礁",
             "period": "早期", "phases": [{"era": "早期", "note": "还没受伤"}],
             "source": "materials/raw/secret.md", "locked": True},
            {"id": "c002", "name": "周砚清", "role": "巡夜人",
             "traits": ["谨慎"], "snippet": "不该出现的秘密简介",
             "source": "materials/raw/c002.md", "locked": False},
            {"id": "c003", "name": "沈灯", "role": "记录员", "traits": ["冷静"]},
        ],
        "world": {
            "locations": [{"id": "loc1", "name": "灰闸口",
                           "description": "退潮才露出来的旧闸"}],
            "factions": [{"id": "f001", "name": "灯枢堂", "description": "旧商号"}],
            "items": [{"id": "i001", "name": "旧钥匙", "description": "生了铜绿的钥匙"}],
            "magic_system": [], "rules": [],
        },
    }
    (tmp / "data/setting/setting.json").write_text(
        json.dumps(setting, ensure_ascii=False, indent=2), encoding="utf-8")

    assert LC.save_planning_card(
        tmp, "volume", "1", premise="船队被困在灰闸口。", major_conflict="旧钥匙归谁。",
        key_turning_points=["拾到钥匙", "雨夜上门", "钥匙换手"],
        start_state="灯还亮着", end_state="钥匙被收进衣袋", confirmed=True)[0]
    assert LC.save_planning_card(
        tmp, "part", "p1", volume="1", premise="篇前提",
        key_turning_points=["第一次交锋"], start_state="篇初", end_state="篇末",
        continuity_notes="篇连续性：雨夜不断", confirmed=True)[0]
    assert LC.save_planning_card(
        tmp, "scene", "s1", volume="1", part="p1", premise="场景前提",
        key_turning_points=["场景转折"], start_state="场景初", end_state="场景末",
        continuity_notes="场景连续性：灯色由冷转暖", confirmed=True)[0]
    assert LC.save_planning_card(tmp, "volume", "2", premise="第二卷秘密前提",
                                 confirmed=True)[0]
    assert LC.save_planning_card(tmp, "part", "p2", volume="2",
                                 premise="第二卷篇前提", confirmed=True)[0]
    assert LC.save_planning_card(tmp, "scene", "s2", volume="2", part="p2",
                                 premise="第二卷场景前提", confirmed=True)[0]

    assert LC.set_chapter_scope(
        tmp, 2, volume="1", part="p1", scene="s1",
        participants=["character:c001", "faction:f001", "location:loc1", "item:i001"],
        confirmed=True)[0]
    assert LC.save_entity_state_card(
        tmp, "1", "character:c001", participation_scope="本卷主角",
        current_goal="找回旧钥匙", start_state="警觉", planned_end_state="交出钥匙",
        arc_progress=35, psychological_state="警惕但克制", public_state="平静",
        hidden_state="知道灰线秘密", confirmed=True)[0]
    assert LC.save_entity_state_card(
        tmp, "1", "faction:f001", participation_scope="本卷背景势力",
        current_goal="守住旧闸", start_state="观望", planned_end_state="参与争夺",
        arc_progress=10, public_state="中立", hidden_state="暗中观察", confirmed=True)[0]
    assert LC.save_entity_state_card(
        tmp, "1", "character:c002", participation_scope="非参与角色",
        planned_end_state="不该出现的非参与角色状态", arc_progress=50, confirmed=True)[0]
    assert LC.save_entity_state_card(
        tmp, "2", "character:c001", participation_scope="第二卷状态",
        planned_end_state="不该出现的他卷状态", arc_progress=60, confirmed=True)[0]

    raw1 = "第一章\nraw old text 不应出现。\n"
    refined1 = "第一章\n灰闸口退潮了，岑渡站在旧闸边。\n"
    ch2 = "第二章\n还在构思中不该出现的本章原文。\n"
    (tmp / "data/chapters/raw/01.md").write_text(raw1, encoding="utf-8")
    (tmp / "data/chapters/refined/01.md").write_text(refined1, encoding="utf-8")
    (tmp / "data/chapters/raw/02.md").write_text(ch2, encoding="utf-8")
    # 第 1 章大纲：用于“无章段映射时从大纲推断参与实体”
    (tmp / "data/outline/chapters/01.md").write_text(
        "# 第1章\n\n- 核心事件：岑渡在灰闸口捡到旧钥匙\n- 涉及角色：岑渡\n", encoding="utf-8")

    SS.save_state(tmp, {
        "events": [
            {"chapter": 1, "type": "death", "who": "岑渡",
             "evidence": "岑渡沉入水中"},
            {"chapter": 1, "type": "hold_item", "who": "岑渡", "item": "旧钥匙",
             "evidence": "岑渡握紧旧钥匙"},
            {"chapter": 1, "type": "lose_item", "who": "周砚清", "item": "旧钥匙",
             "evidence": "周砚清丢了旧钥匙"},
            {"chapter": 1, "type": "hold_item", "who": "岑渡", "item": "银徽",
             "evidence": "岑渡拿到银徽"},
            {"chapter": 2, "type": "hold_item", "who": "岑渡", "item": "旧钥匙",
             "evidence": "第二章才拿到"},
            {"chapter": 1, "type": "act", "who": "岑渡", "evidence": "岑渡推门"},
            {"chapter": 1, "type": "time", "year": 940, "evidence": "940年"},
            {"chapter": 1, "type": "unknown_name", "name": "错名", "like": "岑渡",
             "evidence": "疑似错名"},
        ],
        "conflicts": [],
    })

    ledger = {
        "schema": 1,
        "written_scopes": ["volume:2"],
        "records": [
            {"id": "fs-cur", "title": "灰闸口的灯", "content": "灯为何不灭",
             "status": "planned",
             "planting_position": {"scope": "volume", "id": "1"},
             "resolution_position": {"scope": "volume", "id": "1"}},
            {"id": "fs-overdue", "title": "雨夜欠账", "content": "三年前放下的账还没收",
             "status": "planted",
             "planting_position": {"scope": "volume", "id": "1"},
             "resolution_position": {"scope": "volume", "id": "2"}},
            {"id": "fs-other", "title": "第二卷未收伏笔", "content": "只属于第二卷",
             "status": "planned",
             "planting_position": {"scope": "volume", "id": "2"},
             "resolution_position": {"scope": "volume", "id": "2"}},
            {"id": "fs-resolved", "title": "已收回的秘密", "content": "不能进未收回清单",
             "status": "resolved",
             "planting_position": {"scope": "volume", "id": "1"},
             "resolution_position": {"scope": "volume", "id": "1"}},
            {"id": "fs-abandoned", "title": "已放弃的线", "content": "不能进未收回清单",
             "status": "abandoned",
             "planting_position": {"scope": "volume", "id": "1"},
             "resolution_position": {"scope": "volume", "id": "1"}},
            {"id": "fs-overdue-other", "title": "他卷超期", "content": "也必须出现",
             "status": "planted",
             "planting_position": {"scope": "volume", "id": "2"},
             "resolution_position": {"scope": "volume", "id": "2"}},
        ],
    }
    FL.ledger_path(tmp).write_text(
        json.dumps(ledger, ensure_ascii=False, indent=2), encoding="utf-8")
    return tmp, refined1


def _err(fn):
    try:
        fn()
        return None
    except W.ContextError as e:
        return str(e)
    except Exception as e:                                   # noqa: BLE001
        return "OTHER: %s: %s" % (type(e).__name__, e)


def main():
    tmp, refined1 = _fixture()
    try:
        before = _tree_hash(tmp)
        result = W.build_context(tmp, chapter=2)
        check("零写：build_context 前后整棵目录字节不变", _tree_hash(tmp) == before)
        check("章 / 范围 / 参与实体",
              result["chapter"] == 2
              and result["scope"] == {"volume": "1", "part": "p1", "scene": "s1"}
              and result["participants"] == [
                  "character:c001", "faction:f001", "location:loc1", "item:i001"],
              (result.get("scope"), result.get("participants")))
        manifest = result["manifest"]
        rows = manifest["fields"]
        wl = manifest["whitelist"]
        bad = [r for r in rows if r.get("field") not in (wl.get(r.get("section")) or [])]
        check("manifest 每个字段都能在白名单里找到",
              manifest["violations"] == [] and not bad, (manifest["violations"], bad[:3]))
        sections = {r["section"] for r in rows}
        check("白名单覆盖：规划 / 实体档案 / 分卷状态 / 事实 / 伏笔 / preceding",
              {"planning.volume", "planning.part", "planning.scene",
               "entity.profile", "entity.volume_state", "entity.facts",
               "foreshadow", "preceding"} <= sections, sorted(sections))

        ctx = result["context"]
        block = result["block"]
        check("规划卡只带当前段三层（含连续性备注）",
              ctx["planning"]["volume"].get("premise") == "船队被困在灰闸口。"
              and ctx["planning"]["part"].get("continuity_notes") == "篇连续性：雨夜不断"
              and ctx["planning"]["scene"].get("continuity_notes") == "场景连续性：灯色由冷转暖"
              and "第二卷秘密前提" not in block
              and "第二卷场景前提" not in block, ctx.get("planning"))
        check("卷卡只有白名单字段（无 id/updated_at/volume）",
              set(ctx["planning"]["volume"]) <= set(LC.PLANNING_FIELDS["volume"])
              and "id" not in ctx["planning"]["volume"]
              and "updated_at" not in ctx["planning"]["volume"], ctx["planning"]["volume"])

        ents = ctx["entities"]
        check("只出现 4 个参与实体（数量与顺序一致）", len(ents) == 4, len(ents))
        check("每实体只含白名单档案/状态字段",
              all(set(e) <= {"profile", "volume_state"} for e in ents)
              and all(set((e.get("profile") or {})) <= set(W.ENTITY_PROFILE_FIELDS) for e in ents)
              and all(set((e.get("volume_state") or {})) <= set(LC.STATE_CARD_FIELDS)
                      for e in ents), [sorted((e.get("profile") or {})) for e in ents])
        c1 = next(e for e in ents if (e.get("profile") or {}).get("name") == "岑渡")
        check("角色档案来自设定集可见字段",
              c1["profile"].get("role") == "引航员"
              and c1["profile"].get("traits") == ["寡言", "记路"]
              and c1["profile"].get("abilities") == ["读潮"]
              and c1["profile"].get("relations") == ["灯枢堂（雇主）"]
              and c1["profile"].get("summary") == "认得每一道暗礁"
              and c1["profile"].get("period") == "早期"
              and c1["profile"].get("phases") == ["早期：还没受伤"], c1)
        check("分卷状态只取当前卷第 1 卷，且不含他卷状态",
              c1.get("volume_state", {}).get("arc_progress") == 35
              and c1["volume_state"].get("hidden_state") == "知道灰线秘密"
              and "不该出现的他卷状态" not in block
              and "第二卷状态" not in block, c1.get("volume_state"))
        check("非参与角色 c002 的档案/状态完全不在 context/manifest/block",
              "周砚清" not in block and "巡夜人" not in block
              and "不该出现的秘密简介" not in block
              and "不该出现的非参与角色状态" not in block
              and not any(r.get("item_id") == "character:c002" for r in rows)
              and "character:c002" not in result["participants"]
              and all((e.get("profile") or {}).get("name") != "周砚清" for e in ents))
        check("内部字段不进 block（id/source/entity_id/updated_at/chapter_scopes）",
              all(s not in block for s in (
                  "materials/raw/secret.md", "materials/raw/c002.md",
                  "updated_at", "entity_id", "chapter_scopes", "fs-cur", "fs-overdue")),
              block[:400])
        check("locked 是语义标记：只出现在确实 locked 的条目上，且渲染为“不可违逆”",
              c1["profile"].get("locked") is True
              and "locked 条目，绝对不可违逆" in block
              and all(not (e.get("profile") or {}).get("locked")
                      for e in ents if e is not c1))
        check("实体档案不包含 source/id/entity_id",
              all(not (set(e.get("profile") or {}) & {"source", "id", "entity_id"})
                  for e in ents))
        check("block 里确实有参与实体档案（不是空壳）",
              "岑渡（角色）" in block and "灰闸口（地点）" in block
              and "旧钥匙（物品）" in block and "灯枢堂（势力）" in block, block[:500])

        facts = ctx.get("facts") or []
        check("事实：死亡/持有物品进清单；章>=2/非参与/act/time/错名不进",
              any("岑渡沉入水中" in (f.get("detail") or "") for f in facts)
              and any("岑渡握紧旧钥匙" in (f.get("detail") or "") for f in facts)
              and all("周砚清" not in json.dumps(f, ensure_ascii=False) for f in facts)
              and all("第二章才拿到" not in (f.get("detail") or "") for f in facts)
              and all("银徽" not in json.dumps(f, ensure_ascii=False) for f in facts)
              and all("岑渡推门" not in (f.get("detail") or "") for f in facts)
              and all("940" not in json.dumps(f, ensure_ascii=False) for f in facts)
              and all("错名" not in json.dumps(f, ensure_ascii=False) for f in facts),
              facts)
        check("事实字段都在白名单里", all(set(f) <= set(W.FACT_FIELDS) for f in facts), facts)

        fores = ctx.get("foreshadows") or []
        titles = [f.get("title") for f in fores]
        check("当前卷未收回 + 超期伏笔都在清单",
              {"灰闸口的灯", "雨夜欠账", "他卷超期"} <= set(titles), titles)
        check("他卷未超期 / 已收回 / 已放弃不进清单",
              all(x not in titles for x in ("第二卷未收伏笔", "已收回的秘密", "已放弃的线")),
              titles)
        check("伏笔只带 title/content 字段",
              all(set(f) <= {"title", "content"} for f in fores), fores)
        check("伏笔标题/内容出现在 block",
              "灰闸口的灯" in block and "灯为何不灭" in block
              and "雨夜欠账" in block and "三年前放下的账还没收" in block
              and "他卷超期" in block and "已收回的秘密" not in block)
        check("manifest 有对应 foreshadow title/content 字段行",
              len([r for r in rows if r["section"] == "foreshadow"
                   and r["field"] == "title"]) == len(fores)
              and len([r for r in rows if r["section"] == "foreshadow"
                       and r["field"] == "content"]) == len(fores), len(fores))

        preceding = ctx.get("preceding") or {}
        check("preceding 是第 1 章 refined 当前最高层原文",
              preceding.get("text") == refined1, preceding.get("text"))
        check("preceding 不是旧 raw 版，也不是当前章正文",
              "raw old text" not in block
              and "还在构思中不该出现的本章原文" not in block, block[:200])
        check("manifest 有 preceding.text 行",
              any(r["section"] == "preceding" and r["field"] == "text" for r in rows))

        print("\n[2] 参数覆盖 / 无映射推断 / 空选择错误")
        r_override = W.build_context(tmp, chapter=2, participants=["character:c002"])
        check("participants 参数覆盖章段映射，只带 c002",
              r_override["participants"] == ["character:c002"]
              and len(r_override["context"]["entities"]) == 1
              and (r_override["context"]["entities"][0].get("profile") or {}).get("name")
              == "周砚清"
              and "岑渡（角色）" not in r_override["block"],
              (r_override.get("participants"), r_override["block"][:200]))
        r1 = W.build_context(tmp, chapter=1)
        check("第 1 章无章段映射：从大纲推断出岑渡（只认名字）",
              "character:c001" in r1["participants"]
              and "character:c002" not in r1["participants"]
              and not r1["context"]["preceding"]
              and not any(r["section"] == "preceding" for r in r1["manifest"]["fields"]),
              (r1.get("participants"), r1["context"].get("preceding")))
        check("无卷映射时未收回伏笔按全书处理并在 notes 说明",
              "第二卷未收伏笔" in [f.get("title") for f in r1["context"]["foreshadows"]]
              and any("全书" in n for n in r1["notes"]), r1.get("notes"))
        r_no_pre = W.build_context(tmp, chapter=2, include_preceding=False)
        check("include_preceding=False 不带 preceding",
              r_no_pre["context"]["preceding"] is None
              and not any(x["section"] == "preceding" for x in r_no_pre["manifest"]["fields"]))
        e = _err(lambda: W.build_context(tmp, chapter=2, participants=["岑渡"]))
        check("参与实体填名字报 ContextError", e and "不是已有实体编号" in e, e)
        e = _err(lambda: W.build_context(tmp, chapter=0))
        check("章号 0 报 ContextError", e and "章号" in e, e)

        print("\n[3] 缺料时明确说（不编）")
        empty = Path(tempfile.mkdtemp(prefix="nf_wctx_empty_"))
        try:
            r_empty = W.build_context(empty, chapter=3)
            check("空工作区：白名单字段为空、violations 为空、notes 说明缺料",
                  r_empty["manifest"]["fields"] == []
                  and r_empty["manifest"]["violations"] == []
                  and r_empty["context"]["entities"] == []
                  and r_empty["context"]["facts"] == []
                  and r_empty["context"]["preceding"] is None
                  and len(r_empty["notes"]) >= 3, r_empty.get("notes"))
            check("空工作区零写（不创建任何文件）",
                  not [x for x in empty.rglob("*") if x.is_file()])
        finally:
            shutil.rmtree(empty, ignore_errors=True)

        print("\n[4] CLI 冒烟（零模型）")
        cli = [sys.executable, str(ROOT / "scripts" / "writing_context.py")]
        r = subprocess.run(cli + ["--chapter", "2", "--root", str(tmp), "--json"],
                           capture_output=True, text=True, encoding="utf-8", timeout=60)
        check("CLI --json 退出 0", r.returncode == 0, (r.returncode, r.stderr[:200]))
        try:
            out = json.loads(r.stdout or "{}")
        except ValueError:
            out = {}
        check("CLI 输出含 context/block/manifest/notes",
              isinstance(out, dict) and "block" in out and "manifest" in out
              and out.get("manifest", {}).get("violations") == []
              and "灰闸口的灯" in (out.get("block") or ""), list(out)[:8])
        r2 = subprocess.run(cli + ["--chapter", "2", "--root", str(tmp), "--manifest-only"],
                            capture_output=True, text=True, encoding="utf-8", timeout=60)
        check("CLI --manifest-only 列出实际字段、不打正文 block",
              r2.returncode == 0 and "实际送入模型的内容清单" in (r2.stdout or "")
              and "planning.volume" in (r2.stdout or "")
              and "灰闸口的灯" not in (r2.stdout or ""), (r2.returncode, r2.stdout[:200]))
        check("CLI 仍零写（跑完目录字节不变）", _tree_hash(tmp) == before)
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
