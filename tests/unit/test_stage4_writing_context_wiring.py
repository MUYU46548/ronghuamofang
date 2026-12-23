# -*- coding: utf-8 -*-
"""stage4 接写作上下文白名单（2026-12-23，第十一批接线）。

## 判什么

`stage4_writing.build_chapter_task` 现在会把卡 5 的 `writing_context` 组装结果
（规划卡 / 分卷状态卡 / 故事事实 / 已确认世界规则卡 / 伏笔账本）追加进任务书，
并把“实际送入模型的内容清单”写到 `data/state/context/chNN_manifest.json`。

1. 新块真的进了任务书（不是只生成了没接）；
2. 只补旧块没有的段：实体档案（traits/relations）与上一章正文不在块里重复；
3. 待确认规则卡、已放弃伏笔、未参与实体、内部字段都不进块；
4. 清单里每字段都在 `WHITELIST`、`violations == []`、和块对得上；
5. 只读：运行后分层卡 / 规则卡 / 账本 / story_state 原字节不变；
6. 组装失败也不阻断写作：打印原因并退回旧上下文块（旧角色卡仍在）。

用法：python tests/unit/test_stage4_writing_context_wiring.py
"""
import contextlib
import hashlib
import io
import json
import os
import shutil
import socket
import sys
import tempfile
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import stage4_writing as S4                                      # noqa: E402
from utils import writing_context as WC                          # noqa: E402
from utils import layered_cards as LC                            # noqa: E402
from utils import world_rule_cards as WRC                        # noqa: E402
from utils import foreshadow_ledger as FL                        # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  -> " + str(detail)[:260]) if (detail and not cond) else ""))


def _write(path, text):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def _hash_files(root, rels):
    out = {}
    for rel in rels:
        p = Path(root) / rel
        out[rel] = hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None
    return out


def build_workspace():
    tmp = Path(tempfile.mkdtemp(prefix="nf_wctx_wiring_"))
    shutil.copytree(ROOT / "prompts", tmp / "prompts",
                    ignore=shutil.ignore_patterns("history", "reference"))
    (tmp / "config").mkdir(parents=True)
    _write(tmp / "config" / "project.yaml",
           'book:\n  name: "白名单接线测试"\n  chapters: 4\n  style_rule: ""\n')
    shutil.copyfile(ROOT / "config" / "system.yaml",
                    tmp / "config" / "system.yaml")
    for d in ("materials/raw", "materials/facts", "materials/skills",
              "data/setting", "data/state", "data/outline/chapters",
              "data/summaries", "data/chapters/raw", "data/canon"):
        (tmp / d).mkdir(parents=True, exist_ok=True)
    _write(tmp / "data" / "setting" / "setting.json", json.dumps({
        "characters": [
            {"id": "c001", "name": "苏芷", "role": "药剂师",
             "traits": ["记性极好"], "relations": {"周砚清": "旧识"}},
            {"id": "c002", "name": "周砚清", "role": "巡夜人",
             "traits": ["寡言"], "relations": {"苏芷": "旧识"}},
            {"id": "c003", "name": "路人甲", "role": "过客"},
        ],
        "world": {
            "locations": [{"id": "loc1", "name": "灰闸口", "desc": "旧码头"}],
            "factions": [], "items": [], "magic_system": [], "rules": [],
        },
        "plot_fragments": [], "timeline": [],
    }, ensure_ascii=False, indent=2))
    _write(tmp / "data" / "outline" / "chapters" / "01.md",
           "# 第1章 起点\n\n- 核心事件：苏芷在灰闸口捡到旧钥匙\n- 涉及角色：苏芷、周砚清\n")
    _write(tmp / "data" / "outline" / "chapters" / "02.md",
           "# 第2章 雾里\n\n- 核心事件：苏芷在灰闸口查钥匙\n- 涉及角色：苏芷、周砚清\n")
    _write(tmp / "data" / "chapters" / "raw" / "01.md",
           "上一章正文唯一句子ABC，不能被重复送进本章上下文。")
    _write(tmp / "data" / "summaries" / "rolling.md",
           "# 滚动摘要\n\n## 全书摘要\n苏芷在灰闸口追查旧案。\n\n## 近期章节\n")
    _write(tmp / "config" / "world_rules.yaml",
           "rules:\n"
           "  - name: 配给制\n"
           "    statement: 本书中货币已废除。\n"
           "    forbidden: [外包]\n"
           "    severity: error\n"
           "  - name: 蒸汽禁令\n"
           "    statement: 未确认的规则Z不许进入任务书。\n"
           "    forbidden: [蒸汽机]\n"
           "    severity: warn\n")
    return tmp


def build_data(tmp):
    """分层卡 / 规则卡 / 账本 / story_state。"""
    ok, _ = LC.save_planning_card(
        tmp, "volume", "v1", premise="船队被困灰闸口。",
        major_conflict="缺粮与缺水。",
        key_turning_points=["发现旧钥匙", "雾散"], start_state="船队停摆。",
        end_state="找到出口。", confirmed=True)
    assert ok
    ok, _ = LC.save_planning_card(tmp, "part", "p1", volume="v1",
                                  premise="篇前提", continuity_notes="篇连续性备注XYZ",
                                  confirmed=True)
    assert ok
    ok, _ = LC.save_planning_card(tmp, "scene", "s1", volume="v1", part="p1",
                                  premise="场景前提", continuity_notes="场景备注QRS",
                                  confirmed=True)
    assert ok
    ok, _ = LC.save_entity_state_card(
        tmp, "v1", "character:c001", participation_scope="主角",
        current_goal="查清旧钥匙来历", start_state="普通药剂师",
        planned_end_state="知道自己是谁", arc_progress=20,
        psychological_state="警觉", public_state="普通药剂师",
        hidden_state="暗记", confirmed=True)
    assert ok
    ok, _ = LC.set_chapter_scope(
        tmp, 2, volume="v1", part="p1", scene="s1",
        participants=["character:c001", "character:c002", "location:loc1"],
        confirmed=True)
    assert ok

    ok, draft = WRC.draft_from_sources(tmp, confirmed=True)
    assert ok, draft
    by_name = {c["name"]: c["id"] for c in draft.get("cards") or []}
    assert "配给制" in by_name and "蒸汽禁令" in by_name
    ok, confirmed = WRC.confirm_card(tmp, by_name["配给制"], confirmed=True)
    assert ok, confirmed

    _write(tmp / "data" / "state" / "story_state.json", json.dumps({
        "version": 1,
        "events": [
            {"chapter": 1, "type": "death", "who": "苏芷",
             "evidence": "事实依据ABC"},
            {"chapter": 1, "type": "death", "who": "路人甲",
             "evidence": "非参与实体事实不该出现"},
            {"chapter": 3, "type": "death", "who": "苏芷",
             "evidence": "未来事实ZZZ"},
        ],
        "conflicts": [],
    }, ensure_ascii=False, indent=2))

    ok, rec = FL.create_record(
        tmp, title="旧钥匙的来历", content="旧钥匙连着二十年前的船队。",
        target_effect="雾散时回收",
        planting_position={"scope": "volume", "id": "v1"},
        resolution_position={"scope": "volume", "id": "v1"})
    assert ok, rec
    ok, rec2 = FL.create_record(
        tmp, title="已放弃的伏笔", content="不该出现在任务书里。",
        planting_position={"scope": "volume", "id": "v1"},
        resolution_position={"scope": "volume", "id": "v1"})
    assert ok, rec2
    ok, msg = FL.set_status(tmp, rec2["id"], "abandoned")
    assert ok, msg


def main():
    tmp = build_workspace()
    old = os.getcwd()
    try:
        build_data(tmp)
        os.chdir(tmp)
        import yaml
        cfg = yaml.safe_load((tmp / "config" / "system.yaml").read_text(encoding="utf-8"))
        proj = yaml.safe_load((tmp / "config" / "project.yaml").read_text(encoding="utf-8"))
        watched = ("data/state/layered_cards.json", "data/state/world_rule_cards.json",
                   "data/state/foreshadow_ledger.json", "data/state/story_state.json")
        before = _hash_files(tmp, watched)

        body = S4.build_chapter_task(
            cfg, proj, 2, "data/outline/chapters/02.md",
            "data/setting/setting.json", "data/summaries/rolling.md", [])
        res = WC.build_context(tmp, 2)
        parts = WC.render_parts(res)
        block = res.get("block") or ""

        print("\n[W1] 白名单内容真的进了任务书（2026-12-23 整段切换）")
        check("块非空", bool(block), block[:120])
        check("角色卡 / 设定条目 / 上一章正文三部分都进任务书",
              all(parts.get(k) and parts[k] in body
                  for k in ("characters", "world", "preceding")),
              {k: bool(parts.get(k)) for k in ("characters", "world", "preceding")})
        check("上下文在“## 输出格式”之前（先读上下文再看输出格式）",
              bool(parts.get("characters"))
              and body.index(parts["characters"]) < body.index("## 输出格式"))
        check("规划卡段进来了", "当前段规划卡" in block and "船队被困灰闸口" in block
              and "缺粮与缺水" in block, block[:200])
        check("关键转折点逐条渲染", "1. 发现旧钥匙" in block and "2. 雾散" in block)
        check("篇/场景连续性备注进来了", "篇连续性备注XYZ" in block
              and "场景备注QRS" in block)
        check("分卷状态卡段进来了", "查清旧钥匙来历" in block
              and "20%" in block and "主角" in block and "暗记" in block)
        check("故事事实进来了（本章之前的参与实体事实）",
              "事实依据ABC" in block and "第1章" in block)
        check("已确认的世界规则卡进来了",
              "世界规则卡（已确认）" in block
              and "本书中货币已废除" in block and "禁止出现：外包" in block
              and "强制方式：违反即失败" in block)
        check("未收回的伏笔账本条目进来了",
              "当前卷未收回的伏笔" in block
              and "旧钥匙的来历" in block and "旧钥匙连着二十年前的船队" in block)

        print("\n[W2] 不该出现的都不出现（白名单 / 未确认 / 未参与 / 内部字段）")
        check("未确认的规则草稿不进块", "蒸汽禁令" not in block and "未确认的规则Z" not in block)
        check("已放弃的伏笔不进块", "已放弃的伏笔" not in block)
        check("未参与实体（路人甲）不进块", "路人甲" not in block)
        check("未来事实（第3章）不进块", "未来事实ZZZ" not in block)
        check("参与实体档案进块（周砚清 / 苏芷 traits 都在，不再是只补状态卡）",
              "周砚清（角色）" in block and "记性极好" in block and "寡言" in block)
        check("上一章正文在块里（preceding 是白名单字段）",
              "上一章正文（preceding）" in block
              and "上一章正文唯一句子ABC" in block)
        check("上一章正文在任务书里只出现一次（不再由旧 prev_tail 重复注入）",
              "上一章正文唯一句子ABC" in body
              and body.count("上一章正文唯一句子ABC") == 1)
        check("旧上下文块不再注入（旧角色卡 / 旧设定条目 / 旧规则块）",
              "### 本章涉及角色卡（写作时严格遵循" not in body
              and "### 相关设定条目（已按本章大纲筛过" not in body
              and "## 本书世界规则（违反即废稿）" not in body)
        bad = [x for x in ("entity_id", "updated_at", "anchor", "chapter_scopes",
                           "locked", "partition") if x in block]
        check("内部字段不送（entity_id / updated_at / anchor / chapter_scopes / locked）",
              not bad, bad)

        print("\n[W3] 清单（实际送入模型的内容清单）")
        mp = tmp / "data" / "state" / "context" / "ch02_manifest.json"
        check("清单文件落盘", mp.is_file(), str(mp))
        manifest = json.loads(mp.read_text(encoding="utf-8")) if mp.is_file() else {}
        rows = manifest.get("fields") or []
        wl = manifest.get("whitelist") or WC.WHITELIST
        bad_rows = [r for r in rows
                    if r.get("field") not in (wl.get(r.get("section")) or ())]
        check("清单 non-empty", bool(rows), rows[:2])
        check("清单每字段都在白名单", not bad_rows, bad_rows[:3])
        check("清单 violations 为空", manifest.get("violations") == [])
        check("清单记录了本次开关（整段切换：档案与上一章都送）",
              (manifest.get("options") or {}).get("include_profiles") is True
              and (manifest.get("options") or {}).get("include_preceding") is True,
              manifest.get("options"))
        secs = {(r.get("section"), r.get("field")) for r in rows}
        for want in (("planning.volume", "premise"),
                     ("planning.part", "continuity_notes"),
                     ("planning.scene", "continuity_notes"),
                     ("entity.volume_state", "current_goal"),
                     ("entity.facts", "detail"),
                     ("world_rules", "statement"),
                     ("foreshadow", "title")):
            check("清单覆盖 %s.%s" % want, want in secs, sorted(secs)[:8])
        check("清单含参与实体档案 traits 与上一章正文",
              ("entity.profile", "traits") in secs
              and ("preceding", "text") in secs)
        check("清单的 notes 带出待确认草稿条数（未进上下文）",
              any("待作者确认" in str(n) for n in manifest.get("notes") or []),
              manifest.get("notes"))

        print("\n[W4] 内容不丢：白名单块里有角色 / 地点 / 规则 / 伏笔 / 上一章")
        check("白名单角色段在任务书里（苏芷 / 周砚清）",
              "苏芷（角色）" in body and "周砚清（角色）" in body)
        check("白名单设定段在任务书里（灰闸口 / 已确认规则 / 伏笔）",
              "灰闸口（地点）" in body and "世界规则卡（已确认）" in body
              and "旧钥匙的来历" in body)

        print("\n[W5] 只读：跑完不写状态文件")
        after = _hash_files(tmp, watched)
        check("分层卡/规则卡/账本/story_state 原字节未变", before == after,
              {k: (before[k], after[k]) for k in before if before[k] != after[k]})

        print("\n[W6] 默认参数不变（其他调用方拿全量档案）")
        full = WC.build_context(tmp, 2, include_preceding=False)
        fblock = full.get("block") or ""
        check("include_profiles 默认 True：档案 traits/关系出现",
              "记性极好" in fblock and "旧识" in fblock)
        frows = full.get("manifest", {}).get("fields") or []
        check("默认清单含 entity.profile.traits",
              any(r["section"] == "entity.profile" and r["field"] == "traits" for r in frows))

        print("\n[W7] 组装失败 → 打印原因、退回旧块、不阻断写作")
        orig = WC.build_context
        try:
            def boom(*a, **k):
                raise RuntimeError("模拟读坏")
            WC.build_context = boom
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                body2 = S4.build_chapter_task(
                    cfg, proj, 2, "data/outline/chapters/02.md",
                    "data/setting/setting.json", "data/summaries/rolling.md", [])
            out = buf.getvalue()
            check("写作没有因上下文组装失败而中断", bool(body2) and "## 输出" in body2)
            check("打印了失败原因", "写作上下文白名单组装失败" in out and "模拟读坏" in out)
            check("退回旧上下文块（旧角色卡 / 旧设定条目仍在）",
                  "### 本章涉及角色卡（写作时严格遵循" in body2
                  and "本章相关地点" in body2)
            check("白名单块没有重复进任务书", "当前段规划卡" not in body2)
        finally:
            WC.build_context = orig
    finally:
        os.chdir(old)
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n" + "=" * 66)
    print("通过 %d / 失败 %d" % (len(PASS), len(FAIL)))
    for f in FAIL:
        print("  FAIL:", f)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
