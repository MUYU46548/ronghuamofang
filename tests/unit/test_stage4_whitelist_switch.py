# -*- coding: utf-8 -*-
"""stage4 整段切换：白名单组装器接管全部上下文（2026-12-23，问卷 S2=B）。

判什么：
1. 旧块（character_cards / world_context / _world_rules_block / prev_tail）在
   白名单组装成功时**不再注入**；
2. 旧/新 prompt 对照：旧块有的时间线（含 locked）、情节碎片（含未启用候选）、
   角色一跳关联（周砚清 / 灯枢堂）、锁定标记，新任务书里**逐项都在**，
   且只出现一次（不重复喂料）；
3. 已确认世界规则卡优先，待确认草稿不进；没有确认卡时回落旧规则源
   （“不许出现 / 该说 / 建议”措辞保留）；
4. manifest 清单覆盖新增段（entity.related / world.timeline / plot_fragment /
   world_rules_legacy），每字段都在 WHITELIST；
5. 组装失败才退回旧块，不阻断写作；
6. 只读：跑完分层卡 / 规则卡 / 设定 / 账本原字节不变。

用法：python tests/unit/test_stage4_whitelist_switch.py
"""
import contextlib
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import stage4_writing as S4                                      # noqa: E402
from utils import layered_cards as LC                            # noqa: E402
from utils import world_rule_cards as WRC                        # noqa: E402
from utils import writing_context as WC                          # noqa: E402
from utils.summary_chain import extract_prev_tail                # noqa: E402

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


SETTING = {
    "characters": [
        {"id": "c001", "name": "岑渡", "role": "引航员",
         "traits": ["寡言"], "relations": {"周砚清": "旧识"},
         "snippet": "认得暗礁",
         "body": "岑渡原文正文ABC，只在任务书出现一次。",
         "links": ["周砚清", "灯枢堂"], "locked": True,
         "period": "早期",
         "phases": [{"era": "早期", "note": "还没受伤"},
                    {"era": "后期", "note": "受过伤"}]},
        {"id": "c002", "name": "周砚清", "role": "巡夜人",
         "traits": ["谨慎"], "snippet": "守夜人", "links": ["岑渡"]},
        {"id": "c003", "name": "沈灯", "role": "记录员", "traits": ["冷静"]},
    ],
    "world": {
        "locations": [{"id": "loc1", "name": "灰闸口",
                       "desc": "退潮才露出的旧闸", "locked": True}],
        "factions": [{"id": "f001", "name": "灯枢堂", "desc": "旧商号"}],
        "items": [{"id": "i001", "name": "旧钥匙", "desc": "生了铜绿的钥匙"}],
        "magic_system": [{"name": "潮汐律", "desc": "潮水按双日循环"}],
        "rules": [],
    },
    "timeline": [
        {"year": 940, "event": "岑渡在灰闸口起航。", "locked": True},
        {"year": 941, "event": "沈灯在别处升职。", "locked": False},
    ],
    "plot_fragments": [
        {"summary": "岑渡在灰闸口发现旧钥匙。", "status": "planned"},
        {"summary": "未启用的候选碎片XYZ。", "status": "unused"},
        {"summary": "与本章无关的碎片。", "status": "used"},
    ],
}


def build_workspace(with_confirmed=True):
    tmp = Path(tempfile.mkdtemp(prefix="nf_whitelist_switch_"))
    shutil.copytree(ROOT / "prompts", tmp / "prompts",
                    ignore=shutil.ignore_patterns("history", "reference"))
    (tmp / "config").mkdir(parents=True)
    _write(tmp / "config" / "project.yaml",
           'book:\n  name: "白名单整段切换测试"\n  chapters: 3\n  style_rule: ""\n')
    shutil.copyfile(ROOT / "config" / "system.yaml",
                    tmp / "config" / "system.yaml")
    for d in ("materials/raw", "materials/facts", "materials/skills",
              "data/setting", "data/state", "data/outline/chapters",
              "data/summaries", "data/chapters/raw", "data/canon"):
        (tmp / d).mkdir(parents=True, exist_ok=True)
    _write(tmp / "data" / "setting" / "setting.json",
           json.dumps(SETTING, ensure_ascii=False, indent=2))
    _write(tmp / "data" / "outline" / "chapters" / "02.md",
           "# 第2章 雾里\n\n- 核心事件：岑渡在灰闸口查旧钥匙\n- 涉及角色：岑渡\n")
    _write(tmp / "data" / "chapters" / "raw" / "01.md",
           "第一章\n上一章正文第一句。\n\n末尾一段衔接。\n")
    _write(tmp / "data" / "summaries" / "rolling.md",
           "# 滚动摘要\n\n## 全书摘要\n岑渡在灰闸口追查旧案。\n")
    _write(tmp / "config" / "world_rules.yaml",
           "rules:\n"
           "  - name: 配给制\n"
           "    statement: 货币已废除，一切供给按配额发放。\n"
           "    forbidden: [外包]\n"
           "    severity: error\n"
           "  - name: 蒸汽禁令\n"
           "    statement: 未确认的规则Z不许进入任务书。\n"
           "    forbidden: [蒸汽机]\n"
           "    severity: warn\n")
    assert LC.set_chapter_scope(
        tmp, 2, participants=["character:c001"], confirmed=True)[0]
    assert LC.save_entity_state_card(
        tmp, "v1", "character:c001", participation_scope="主角",
        current_goal="查清旧钥匙来历", planned_end_state="知道真相",
        arc_progress=20, confirmed=True)[0]
    if with_confirmed:
        ok, draft = WRC.draft_from_sources(tmp, confirmed=True)
        assert ok and draft.get("created") == 2, draft
        by_name = {c["name"]: c["id"] for c in draft.get("cards") or []}
        ok, _ = WRC.confirm_card(tmp, by_name["配给制"], confirmed=True)
        assert ok
    return tmp


def main():
    tmp = build_workspace()
    old = os.getcwd()
    try:
        os.chdir(tmp)
        import yaml
        cfg = yaml.safe_load((tmp / "config" / "system.yaml").read_text(encoding="utf-8"))
        proj = yaml.safe_load((tmp / "config" / "project.yaml").read_text(encoding="utf-8"))
        watched = ("data/state/layered_cards.json",
                   "data/state/world_rule_cards.json",
                   "data/setting/setting.json")
        before = _hash_files(tmp, watched)

        outline_path = "data/outline/chapters/02.md"
        setting_path = "data/setting/setting.json"
        outline_text = (tmp / outline_path).read_text(encoding="utf-8")
        prev_tail = extract_prev_tail(tmp / "data/chapters/raw/01.md", 4)

        old_chars = S4._extract_character_cards_for_chapter(setting_path, outline_path)
        old_world = S4._extract_world_context(
            setting_path, outline_text, involved=S4._involved_names(outline_text))
        old_rules = S4._world_rules_block()

        body = S4.build_chapter_task(cfg, proj, 2, outline_path, setting_path,
                                     "data/summaries/rolling.md", prev_tail)
        res = WC.build_context(tmp, 2, setting_path=setting_path)
        manifest = json.loads(
            (tmp / "data/state/context/ch02_manifest.json").read_text(encoding="utf-8"))

        print("\n[1] 夹具：旧块确实有内容（对照才有意义）")
        check("旧角色卡：岑渡 + 一跳关联周砚清",
              "岑渡" in old_chars and "周砚清" in old_chars
              and "关联角色" in old_chars, old_chars[:200])
        check("旧设定条目：地点/势力/时间线/情节碎片",
              all(x in old_world for x in ("灰闸口", "灯枢堂", "旧钥匙",
                                           "本章相关时间线", "情节碎片")),
              old_world[:200])
        check("旧规则块：配给制 + 不许出现",
              "配给制" in old_rules and "不许出现" in old_rules, old_rules[:120])

        print("\n[2] 旧块不再注入：角色卡 / 设定条目 / 旧规则块 / 旧衔接段")
        check("旧角色卡块标题不在任务书里",
              "### 本章涉及角色卡（写作时严格遵循" not in body)
        check("旧设定条目块标题不在任务书里",
              "### 相关设定条目（已按本章大纲筛过" not in body)
        check("旧规则块（未确认来源）不在任务书里",
              "## 本书世界规则（违反即废稿）" not in body)
        check("任务书里没有旧 prev_tail 的重复注入（上一章只出现一次）",
              body.count("上一章正文第一句。") == 1
              and body.count("末尾一段衔接。") == 1)

        print("\n[3] 旧/新对照：旧块里的时间线 / 情节碎片 / 一跳关联 / 锁定语义都在")
        check("时间线（含 locked）在：旧块与新任务书都有",
              "[940] 岑渡在灰闸口起航。（locked）" in old_world
              and "- [940] 岑渡在灰闸口起航。（locked）" in body)
        check("未命中的时间线不进（沈灯在别处升职）",
              "沈灯在别处升职" not in old_world
              and "沈灯在别处升职" not in body)
        check("情节碎片（命中 + 未启用候选）在：旧块与新任务书都有",
              "岑渡在灰闸口发现旧钥匙。" in old_world
              and "未启用的候选碎片XYZ。" in old_world
              and "岑渡在灰闸口发现旧钥匙。（planned）" in body
              and "未启用的候选碎片XYZ。（未启用，可作候选素材）" in body)
        check("未命中的已用碎片不进",
              "与本章无关的碎片。" not in body)
        check("角色一跳关联在（周砚清）：旧块提示关联，新块标“未必在本章出场”",
              "关联角色" in old_chars and "周砚清" in old_chars
              and "### 周砚清（角色）（关联项，未必在本章出场）" in body)
        check("设定条目一跳关联在（灯枢堂）",
              "灯枢堂" in old_world
              and "### 灯枢堂（势力）（关联项，未必在本章出场）" in body)
        check("直接命中的地点/物品在（灰闸口 / 旧钥匙）",
              "### 灰闸口（地点）" in body and "### 旧钥匙（物品）" in body)
        check("锁定语义不变：角色/地点/timeline 都带 locked 标记",
              "岑渡（角色）（locked 条目，绝对不可违逆）" in body
              and "灰闸口（地点）（locked 条目，绝对不可违逆）" in body
              and "（locked）" in body)
        check("未锁定条目不乱标 locked",
              "周砚清（角色）（locked" not in body
              and "灯枢堂（势力）（locked" not in body)
        check("时期演变提示仍在（只写本章所处那一版）",
              "只写本章所处时期的那一版" in body
              and "早期：还没受伤" in body)
        check("原文全文在（不再截成简介）",
              "岑渡原文正文ABC，只在任务书出现一次。" in body)

        print("\n[4] 不重复喂料（同一内容只出现一次）")
        for token in ("岑渡原文正文ABC", "退潮才露出的旧闸", "旧商号", "生了铜绿的钥匙",
                      "岑渡在灰闸口起航。", "未启用的候选碎片XYZ。"):
            check("只出现一次：%s" % token, body.count(token) == 1,
                  body.count(token))

        print("\n[5] 规则源优先级：确认卡优先，待确认不进")
        check("已确认规则卡内容在（含合并后的违禁词）",
              "配给制" in body and "禁止出现：外包" in body
              and "世界规则卡（已确认）" in body)
        check("待确认规则草稿不进", "蒸汽禁令" not in body
              and "蒸汽机" not in body)
        check("旧规则块没有与确认卡并用（不同时出现）",
              "## 本书世界规则（违反即废稿）" not in body)

        print("\n[6] manifest 清单覆盖新增段，字段都在白名单")
        rows = manifest.get("fields") or []
        wl = manifest.get("whitelist") or WC.WHITELIST
        bad = [r for r in rows if r.get("field") not in (wl.get(r.get("section")) or ())]
        check("每字段都在白名单", manifest.get("violations") == [] and not bad, bad[:3])
        secs = {(r.get("section"), r.get("field")) for r in rows}
        for want in (("entity.profile", "body"), ("entity.profile", "locked"),
                     ("entity.related", "name"), ("world.timeline", "event"),
                     ("world.timeline", "locked"), ("plot_fragment", "summary"),
                     ("world_rules", "statement"), ("preceding", "text")):
            check("清单覆盖 %s.%s" % want, want in secs, sorted(secs))
        check("清单含本次整段切换开关",
              (manifest.get("options") or {}).get("include_profiles") is True
              and (manifest.get("options") or {}).get("include_preceding") is True,
              manifest.get("options"))
        check("有确认卡时清单不含 world_rules_legacy",
              not any(r.get("section") == "world_rules_legacy" for r in rows))
        check("块由 context 渲染且非空", bool(res.get("block")))

        print("\n[7] 没有确认卡 → 回落旧规则源（措辞保留）")
        (tmp / "data/state/world_rule_cards.json").unlink()
        body2 = S4.build_chapter_task(cfg, proj, 2, outline_path, setting_path,
                                      "data/summaries/rolling.md", prev_tail)
        manifest2 = json.loads(
            (tmp / "data/state/context/ch02_manifest.json").read_text(encoding="utf-8"))
        check("旧规则源内容进任务书（不许出现 / 该说 / 建议）",
              "## 本书世界规则（违反即废稿）" in body2
              and "不许出现：外包" in body2 and "[建议]" in body2, body2[-400:])
        check("回落时 manifest 标 world_rules_legacy",
              any(r.get("section") == "world_rules_legacy"
                  for r in manifest2.get("fields") or []))
        check("回落时不再出现确认卡标题",
              "世界规则卡（已确认）" not in body2)

        print("\n[8] 组装失败 → 旧块兜底，不阻断写作")
        orig = WC.build_context
        try:
            def boom(*a, **k):
                raise RuntimeError("模拟读坏")
            WC.build_context = boom
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                body3 = S4.build_chapter_task(cfg, proj, 2, outline_path, setting_path,
                                              "data/summaries/rolling.md", prev_tail)
            out = buf.getvalue()
            check("写作没有中断", bool(body3) and "## 输出格式" in body3)
            check("打印失败原因", "写作上下文白名单组装失败" in out and "模拟读坏" in out)
            check("旧块兜底（旧角色卡 / 旧设定条目 / 旧规则块）",
                  "### 本章涉及角色卡（写作时严格遵循" in body3
                  and "### 相关设定条目（已按本章大纲筛过" in body3
                  and "## 本书世界规则（违反即废稿）" in body3)
        finally:
            WC.build_context = orig

        print("\n[9] 只读：状态文件原字节不变")
        after = _hash_files(tmp, watched)
        check("分层卡 / 规则卡 / 设定未被改",
              all(before[k] == after[k] for k in watched if k != "data/state/world_rule_cards.json"),
              {k: (before[k], after[k]) for k in watched if before[k] != after[k]})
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
