# -*- coding: utf-8 -*-
"""写前问询台（briefing）判据（2026-12-02）。

## 这一层验什么

界面形态未定论，所以这里**只验数据层**：问卷 → 规格书 → setting.json
→ stage1 空转 → stage2/4 能读。**全程零 token、不调模型。**

## 判据

- B1 题面完整：15 题、三层、**每题都有验收判据**（没判据的题 = 问了白问）
- B2 保存：题号/选项号/否决/自写 四类校验；未答不补默认值；备份留得住
- B3 映射：只写 selected 分支；idea/dropped 进 not_adopted，**不进正典**
- B4 人设五字段全进 traits（不改 setting schema，stage4 直接能抽）
- B5 实体分类落对桶（地点/势力/规则/物品）
- B6 **端到端**：无素材也能让 stage1 空转通过、stage2 摘要与 stage4 角色卡都读到
- B7 没有人物时给占位，**但不编名字**（明写"待定主角"）
- B8 回读校验：写坏就报错，不静默成功

用法：python tests/unit/test_briefing.py
"""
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

from utils import briefing as B                                      # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  → " + str(detail)[:200]) if detail else ""))


def sandbox():
    tmp = Path(tempfile.mkdtemp(prefix="nf_brief_"))
    (tmp / "data" / "setting").mkdir(parents=True)
    (tmp / "materials" / "raw").mkdir(parents=True)
    return tmp


SPEC = {
    "schema": 1,
    "plan": {"title": "本格推理 · 密室拼图", "tags": ["推理", "密室"]},
    "answers": {
        "q_tone": {"mode": "pick", "oid": 0},
        "q_pov": {"mode": "pick", "oid": 1},
        "q_grain": {"mode": "pick", "oid": 0},
        "q_bound": {"mode": "custom", "text": "不写真实宗教"},
        "q_emo": {"mode": "veto"},
    },
    "brain": "修表匠。所有坏表停在同一时刻。",
    "characters": [
        {"id": "c1", "name": "沈砚", "role": "落魄机关术师",
         "motive": "找回师父的图纸", "tone": "寡言，短句",
         "flaw": "不信人", "talk": "沉默"},
        {"id": "c2", "name": "程砧", "role": "边城守卫队长",
         "motive": "查清军械失窃", "tone": "硬", "flaw": "急躁", "talk": "抢话"},
    ],
    "relations": [{"a": "c1", "b": "c2", "type": "亦敌亦友"}],
    "entities": [
        {"name": "废屋", "cat": "地点", "desc": "城西塌了一半的老宅"},
        {"name": "守卫营", "cat": "组织", "desc": "边城驻军"},
        {"name": "存声", "cat": "规则", "desc": "把一句话压进石头"},
        {"name": "读数图", "cat": "物品", "desc": "换算机关齿位的铜盘"},
    ],
    "outline": [
        {"t": "开局：图纸失窃", "st": "selected", "note": "师父死了"},
        {"t": "支线：师徒旧账", "st": "idea"},
        {"t": "废案：双主角对调", "st": "dropped"},
    ],
}


# ======================================================================= B1
def case_questionnaire():
    print("\n[B1] 题面：三层 / 每题都有验收判据")
    q = B.questionnaire()
    # 2026-12-07（S2+S3）：题量不再固定 15 —— 按题材组装，落在 [15, 200]。
    # 判据改成查区间 + 查“15 条骨架题仍然全在”（它们的三层结构不能被推翻）。
    check("B1 题量落在 [15, 200]", 15 <= q["total"] <= 200, q["total"])
    check("B1 15 条骨架题仍在",
          all(x["id"] in {y["id"] for y in q["questions"]} for x in B.QUESTIONS),
          len(B.QUESTIONS))
    check("B1 三层齐全", [l["id"] for l in q["layers"]] == ["L1", "L2", "L3"])
    check("B1 每题都归到某一层",
          all(x["layer"] in ("L1", "L2", "L3") for x in q["questions"]))
    # 这是问卷系统的既有要求：没有验收判据的题等于问了白问
    no_accept = [x["id"] for x in q["questions"] if not str(x.get("accept") or "").strip()]
    check("B1 **每题都带验收判据**", not no_accept, no_accept)
    thin_opts = [x["id"] for x in q["questions"] if len(x.get("opts") or []) < 2]
    check("B1 每题至少 2 个选项（否则不是选择题）", not thin_opts, thin_opts)
    check("B1 人设话多三档在",
          set(q["talk_levels"]) == {"抢话", "适中", "沉默"}, q["talk_levels"])
    check("B1 实体四类桶与 setting_brief 同口径",
          set(q["entity_buckets"].values()) ==
          {"locations", "factions", "magic_system", "items"},
          q["entity_buckets"])


# ======================================================================= B2
def case_save():
    print("\n[B2] 保存：四类校验 + 不补默认值 + 备份")
    tmp = sandbox()
    try:
        ok, msg = B.save_spec(SPEC, tmp)
        check("B2 正常规格书能存", ok, msg)
        check("B2 落盘路径 = data/spec/spec.json",
              (tmp / "data" / "spec" / "spec.json").is_file())
        loaded = B.load_spec(tmp)
        check("B2 回读一致（答案条数）",
              len((loaded or {}).get("answers") or {}) == len(SPEC["answers"]))

        # 未答的题不许被补成默认值
        check("B2 未答的题不补默认值（只有 5 题有答案）",
              len(loaded["answers"]) == 5, len(loaded["answers"]))
        check("B2 未答的题在 spec 里真的不存在",
              "q_density" not in loaded["answers"])

        # 四类校验
        bad = dict(SPEC, answers={"q_nope": {"mode": "pick", "oid": 0}})
        ok2, msg2 = B.save_spec(bad, tmp)
        check("B2 拼错题号 → 拒收", not ok2 and "未知题号" in msg2, msg2)

        bad2 = dict(SPEC, answers={"q_tone": {"mode": "pick", "oid": 99}})
        ok3, msg3 = B.save_spec(bad2, tmp)
        check("B2 选项号越界 → 拒收", not ok3 and "越界" in msg3, msg3)

        bad3 = dict(SPEC, answers={"q_tone": {"mode": "weird"}})
        ok4, msg4 = B.save_spec(bad3, tmp)
        check("B2 mode 非法 → 拒收", not ok4 and "mode 非法" in msg4, msg4)

        bad4 = dict(SPEC, answers={"q_bound": {"mode": "custom", "text": "  "}})
        ok5, msg5 = B.save_spec(bad4, tmp)
        check("B2 选了“自己写”却空着 → 拒收", not ok5 and "没写内容" in msg5, msg5)

        # 拒收时不许破坏盘上已有内容
        still = B.load_spec(tmp)
        check("B2 拒收不改动盘上原文件",
              len(still["answers"]) == 5, len(still["answers"]))

        # 备份
        B.save_spec(dict(SPEC, brain="改了一版"), tmp)
        hist = list((tmp / "data" / "spec" / "history").glob("spec_*.json"))
        check("B2 覆盖写前留了备份", len(hist) >= 1, len(hist))

        # 文件不存在是正常状态，不是错误
        tmp2 = sandbox()
        check("B2 没有规格书时 load 返回 None（不报错）",
              B.load_spec(tmp2) is None)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        shutil.rmtree(tmp2, ignore_errors=True)


# ======================================================================= B3
def case_mapping():
    print("\n[B3] 映射：只写 selected，未采用的分支不进正典")
    st = B.spec_to_setting(SPEC)
    check("B3 四顶层键齐全",
          set(st) >= {"characters", "world", "plot_fragments", "timeline"})
    check("B3 只收 selected 一条分支",
          len(st["plot_fragments"]) == 1, len(st["plot_fragments"]))
    check("B3 selected 的内容对",
          st["plot_fragments"][0]["summary"] == "开局：图纸失窃",
          st["plot_fragments"])
    na = st["_meta"]["spec"]["not_adopted"]
    check("B3 idea/dropped 进了 not_adopted（留痕）", len(na) == 2, na)
    check("B3 not_adopted 带状态",
          {x["state"] for x in na} == {"idea", "dropped"}, na)
    # 反证：未采用的分支标题绝不能出现在正典的任何正文里
    blob = json.dumps({"characters": st["characters"], "world": st["world"],
                       "plot_fragments": st["plot_fragments"]},
                      ensure_ascii=False)
    check("B3 未采用分支的标题**不在正典正文里**",
          "师徒旧账" not in blob and "双主角对调" not in blob, blob[:200])
    check("B3 答案以人读结论文本存（不是 oid）",
          st["_meta"]["spec"]["answers"]["q_tone"].startswith("冷峻克制"),
          st["_meta"]["spec"]["answers"])
    check("B3 否决题如实记成“留白待定”",
          "留白待定" in st["_meta"]["spec"]["answers"]["q_emo"],
          st["_meta"]["spec"]["answers"]["q_emo"])
    check("B3 自写题存用户原话",
          "不写真实宗教" in st["_meta"]["spec"]["answers"]["q_bound"],
          st["_meta"]["spec"]["answers"]["q_bound"])
    check("B3 验收判据跟着答案一起存（下游能对照）",
          "冷峻克制" not in st["_meta"]["spec"]["acceptance"]
          and st["_meta"]["spec"]["acceptance"]["q_tone"].startswith("抽查"),
          st["_meta"]["spec"]["acceptance"])


# ======================================================================= B4
def case_persona():
    print("\n[B4] 人设五字段全进 traits（不改 schema）")
    st = B.spec_to_setting(SPEC)
    by = {c["name"]: c for c in st["characters"]}
    sy = by["沈砚"]
    joined = "|".join(sy["traits"])
    check("B4 动机在", "动机：找回师父的图纸" in joined, sy["traits"])
    check("B4 语气在", "语气：寡言，短句" in joined, sy["traits"])
    check("B4 缺陷在", "缺陷：不信人" in joined, sy["traits"])
    check("B4 话多（沉默）在", "话多：沉默" in joined, sy["traits"])
    check("B4 话多是“适中”时不写进 traits（噪音）",
          all("话多：适中" not in t for t in by["程砧"]["traits"]),
          by["程砧"]["traits"])
    check("B4 关系按名字落地（不是 id）",
          any(r["to"] == "程砧" for r in sy["relations"]), sy["relations"])
    check("B4 关系双向都有",
          any(r["to"] == "沈砚" for r in by["程砧"]["relations"]),
          by["程砧"]["relations"])

    # 关键：不改 setting schema —— 现有 normalize_character 必须能读
    from utils import setting_schema
    nc = setting_schema.normalize_character(sy)
    check("B4 既有 normalize_character 能读（未改 schema）",
          nc and nc["name"] == "沈砚" and nc["traits"], nc)


# ======================================================================= B5
def case_entities():
    print("\n[B5] 实体分类落对桶")
    st = B.spec_to_setting(SPEC)
    w = st["world"]
    check("B5 地点 → locations", any(x["name"] == "废屋" for x in w["locations"]),
          w)
    check("B5 组织 → factions", any(x["name"] == "守卫营" for x in w["factions"]),
          w)
    check("B5 规则 → magic_system",
          any(x["name"] == "存声" for x in w["magic_system"]), w)
    check("B5 物品 → items", any(x["name"] == "读数图" for x in w["items"]), w)


# ======================================================================= B6
def case_end_to_end():
    print("\n[B6] 端到端：无素材也能跑（stage1 空转 → stage2/4 能读）")
    tmp = sandbox()
    cwd = os.getcwd()
    try:
        ok, msg = B.save_spec(SPEC, tmp)
        check("B6 规格书已存", ok, msg)
        ok2, msg2, stats = B.apply_to_setting(root=tmp)
        check("B6 写进 setting.json", ok2, msg2)
        check("B6 统计对（2 人 / 4 实体 / 1 伏笔）",
              stats["characters"] == 2 and stats["world"] == 4
              and stats["fragments"] == 1, stats)

        # 关键：materials/raw 是空的，stage1 必须空转通过而不是判失败
        os.chdir(tmp)
        import stage1_consolidate as s1

        class P:
            def mark_stage_done(self, n):
                self.done = n

            def set_stage(self, *a, **k):
                self.failed = (a, k)

        p = P()
        p.done = None
        p.failed = None
        ok3, msg3 = s1.run_stage({}, {"materials": {"use_scraps": False}},
                                 p, None, None, client=object())
        check("B6 **无素材时 stage1 空转通过**（原本会报 materials/raw 为空）",
              ok3, msg3)
        check("B6 stage1 被标 done（不是 failed）",
              p.done == 1 and p.failed is None, (p.done, p.failed))

        # stage2 的输入
        from utils import setting_brief
        brief = setting_brief.build("data/setting/setting.json")
        check("B6 stage2 摘要能读到 2 个角色",
              brief["stats"]["characters"] == 2, brief["stats"])
        check("B6 stage2 摘要能读到 4 条世界条目（四桶齐全）",
              brief["stats"]["world"] == 4, brief["stats"])
        check("B6 stage2 摘要能读到伏笔",
              brief["stats"]["fragments"] == 1, brief["stats"])

        # stage4 的输入：按大纲点名抽角色卡
        (tmp / "data" / "outline").mkdir(parents=True, exist_ok=True)
        (tmp / "data" / "outline" / "ch01.md").write_text(
            "- 涉及角色：\n  - 沈砚（c1）：主角\n  - 程砧（c2）：守卫\n",
            encoding="utf-8")
        import stage4_writing as s4
        cards = s4._extract_character_cards_for_chapter(
            "data/setting/setting.json", "data/outline/ch01.md")
        check("B6 stage4 能抽到角色卡", "沈砚" in cards and "程砧" in cards,
              cards[:120])
        check("B6 角色卡里带着人设五字段", "语气：寡言" in cards, cards[:200])
    finally:
        os.chdir(cwd)
        shutil.rmtree(tmp, ignore_errors=True)


# ======================================================================= B7
def case_placeholder():
    print("\n[B7] 没人名时给占位，但**不编名字**")
    st = B.spec_to_setting({"answers": {}, "characters": []})
    names = [c["name"] for c in st["characters"]]
    check("B7 仍有一条角色（validate_setting 要求非空）", len(names) == 1, names)
    check("B7 名字明写“待定”，不是编造的人名",
          "待定" in names[0], names)
    check("B7 source 里说清是用户未填",
          "未填" in st["characters"][0]["source"], st["characters"][0]["source"])

    # 反证：占位不能长得像一个真名字（张三 / 无名氏这种"假装有人"的写法）
    fake = ("张三", "李四", "无名氏", "欧阳", "林某")
    check("B7 占位不是常见假名", not any(n in names[0] for n in fake), names)


# ======================================================================= B8
def case_roundtrip_guard():
    print("\n[B8] 回读校验（写坏就报错）")
    tmp = sandbox()
    try:
        # 让 data/setting 变成文件（不是目录）→ 写入必然失败
        bad_root = Path(tempfile.mkdtemp(prefix="nf_bad_"))
        (bad_root / "data").mkdir(parents=True)
        (bad_root / "data" / "setting").write_text("我是文件不是目录",
                                                   encoding="utf-8")
        ok, msg, _ = B.apply_to_setting(SPEC, root=bad_root)
        check("B8 写不进时报错，不静默成功", not ok, msg)
        shutil.rmtree(bad_root, ignore_errors=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def case_guard():
    print("\n[B9] 安全边界：写设定集的端点必须拦住外部 Agent")
    from utils import agent_guard as ag
    forbidden = ag.FORBIDDEN_IN_AGENT_MODE
    check("B9 /briefing/apply 在 Agent 禁用名单里", "/briefing/apply" in forbidden,
          sorted(x for x in forbidden if "briefing" in x))
    # 读侧必须放行 —— 外部 Agent 读题面/规格书/预览是有用的，不该拦
    for path in ("/briefing/questionnaire", "/briefing/spec", "/briefing/preview"):
        check("B9 %s 不在禁用名单（读侧放行）" % path, path not in forbidden)
    # 写规格书本身是创作决策（与 writing_rules / target_words 同档），不拦
    check("B9 POST /briefing/spec 不拦（创作决策，Agent 可代设）",
          "/briefing/spec" not in forbidden)


def case_spec_md_human():
    print("\n[K] 规格书正文必须是人话（brain 不许 str 成 Python 字面量）")
    # 2026-12-02：`spec_md` 原来把 `spec["brain"]`（dict）直接 str() 塞进去，
    # 于是规格书里出现 `{'premise': '', 'rules': ['写作讨论：x｜y']}` —— 
    # 用户看不懂，内部字段名也漏出去了。这与 setting_brief 那次是同一个病。
    spec = {
        "brain": {
            "premise": "一个人回到故乡却发现家没了",
            "genre": "历史",
            "rules": ["写作讨论：内核｜每章推进一件具体的事",
                      "写作讨论：内核｜主角每次选择都要付代价"],
            "taboos": ["写作讨论：内核｜不写超自然设定"],
            "voice": [], "plant": [], "payoff": [], "audience": "",
        },
        "answers": {}, "plan": {}, "characters": [], "relations": [],
    }
    md = B.spec_to_markdown(spec)
    check("K1 正文里没有 Python 字面量痕迹",
          "{'premise'" not in md and "'rules':" not in md, md[:200])
    check("K2 不出现内部字段名 premise/rules/taboos",
          ("premise" not in md and "taboos" not in md), md[:300])
    check("K3 内核内容真的在里面", "一个人回到故乡却发现家没了" in md, md[:200])
    check("K4 约束内容真的在里面",
          "每章推进一件具体的事" in md and "不写超自然设定" in md, md[:400])
    check("K5 用的是人话小标题",
          "一句话内核" in md and "必须做到" in md, md[:400])
    # 空 brain 不该渲染空标题
    md2 = B.spec_to_markdown({"brain": {}, "answers": {}, "plan": {},
                      "characters": [], "relations": []})
    check("K6 brain 为空时不渲染空段", "故事内核" not in md2, md2[:200])


def main():
    print("=" * 66)
    print("  写前问询台（briefing）—— 数据层判据，零 token")
    print("=" * 66)
    case_questionnaire()
    case_save()
    case_mapping()
    case_persona()
    case_entities()
    case_end_to_end()
    case_placeholder()
    case_roundtrip_guard()
    case_guard()
    case_spec_md_human()
    print("\n" + "=" * 66)
    print("  通过 %d / 失败 %d" % (len(PASS), len(FAIL)))
    for f in FAIL:
        print("   x " + f)
    print("=" * 66)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
