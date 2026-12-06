# -*- coding: utf-8 -*-
"""设定库闭环的自检（2026-10-20，台账三·\u300c设定库闭环\u300d）。

覆盖三件事：**增量合并**（不再是整体替换）、**大纲注入**（设定集摘要内联）、
**冲突三态**（后端判据，GUI 只是它的显示层）。

## 主判据

**增量合并（merge_setting_from_vault）**
1. `plot_fragments` / `timeline` **保留**（这是与 `scan` 整体替换的分水岭）
2. 新词条追加，带 `source`/`path`
3. 同名条目**空字段**被补全
4. 同名条目**已有非空值不被覆盖**，差异记进 vault_conflicts.json
5. `locked: true` 的条目**完全不碰**（连空字段也不补）
6. 合并前备份到 history/
7. `base_name` 归一：`苏芷（档案室）` 与 `苏芷` 视为同一人（不重复追加）

**大纲注入（setting_brief.build）**
8. 角色 / 地点势力 / 伏笔 / 时间线四段都在
9. 预算硬裁，且**写明裁掉多少行**（不静默截断）
10. 设定集缺失 / 坏 JSON → 返回 error，**不抛异常**
11. 同名不重复出现（角色与 vault 补充去重）

用法：python tests/unit/test_setting_closure.py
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

import obsidian_integrate as OI                                     # noqa: E402
from utils import setting_brief as SB                               # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           "" if cond else "  → %s" % (detail,)))


SETTING = {
    "characters": [
        {"id": "c001", "name": "苏芷", "role": "档案室整理员",
         "traits": ["记事极细"], "source": "materials/raw/a.md"},
        {"id": "c002", "name": "周砚清", "role": "", "traits": [],
         "source": "materials/raw/b.md"},
        {"id": "c003", "name": "老赵", "role": "巡夜人", "locked": True,
         "source": "materials/raw/c.md"},
    ],
    "world": {"locations": [{"name": "河口三区", "snippet": "旧库房所在"}]},
    "plot_fragments": ["怀表的来历没有交代", "北门的商队每年秋天来一次"],
    "timeline": ["某年冬，封锁开始"],
    "meta": {"source": "stage1"},
}

VAULT_CHARS = [
    {"name": "苏芷", "role": "档案室的整理员", "traits": ["冷静"], "path": "人物/苏芷.md",
     "source": "vault"},
    {"name": "苏芷（档案室）", "role": "整理员", "path": "人物/苏芷（档案室）.md", "source": "vault"},
    {"name": "周砚清", "role": "巡夜人", "path": "人物/周砚清.md", "source": "vault"},
    {"name": "老赵", "role": "巡夜人（旧）", "traits": ["多疑"], "path": "人物/老赵.md",
     "source": "vault"},
    {"name": "新角色·阿岚", "role": "码头记账的", "path": "人物/阿岚.md", "source": "vault"},
]
VAULT_WORLD = [
    {"name": "旧码头", "type": "地点", "snippet": "涨潮时淹掉半截", "path": "地点/旧码头.md"},
    {"name": "盐帮", "type": "势力", "snippet": "控制北门货流", "path": "势力/盐帮.md"},
]


def sandbox():
    tmp = Path(tempfile.mkdtemp())
    (tmp / "data" / "setting").mkdir(parents=True)
    p = tmp / "data" / "setting" / "setting.json"
    p.write_text(json.dumps(SETTING, ensure_ascii=False, indent=2), encoding="utf-8")
    return tmp, p


def with_stub(fn):
    """把 vault 扫描换成固定返回（vault 扫描本身有既有测试，这里只测合并逻辑）。"""
    old_c, old_w = OI.scan_vault_characters, OI.scan_vault_worldbuilding
    OI.scan_vault_characters = lambda vp=None: [dict(x) for x in VAULT_CHARS]
    OI.scan_vault_worldbuilding = lambda vp=None: [dict(x) for x in VAULT_WORLD]
    try:
        return fn()
    finally:
        OI.scan_vault_characters, OI.scan_vault_worldbuilding = old_c, old_w


# ====================================================================== P1
def case_merge():
    print("\n[P1] 增量合并：保留既有内容，只做加法")
    tmp, sp = sandbox()
    try:
        def run():
            import os
            cwd = os.getcwd()
            os.chdir(tmp)
            try:
                return OI.merge_setting_from_vault(None, str(sp),
                                                   "data/setting/vault_conflicts.json")
            finally:
                os.chdir(cwd)
        st = with_stub(run)
        data = json.loads(sp.read_text(encoding="utf-8"))

        check("P1 剧情碎片**保留**（不再是整体替换）",
              data["plot_fragments"] == SETTING["plot_fragments"], data["plot_fragments"])
        check("P1 时间线**保留**", data["timeline"] == SETTING["timeline"], data["timeline"])
        check("P1 stats 统计保留条数", st["kept_fragments"] == 3, st["kept_fragments"])

        names = [c["name"] for c in data["characters"]]
        check("P1 新角色被追加", "新角色·阿岚" in names, names)
        check("P1 base_name 归一：不重复追加\u300c苏芷（档案室）\u300d",
              names.count("苏芷") == 1 and "苏芷（档案室）" not in names, names)
        check("P1 地点被追加", any(w["name"] == "旧码头" for w in data["world"]["locations"]),
              data["world"]["locations"])
        check("P1 势力被追加", any(w["name"] == "盐帮" for w in data["world"]["factions"]),
              data["world"].get("factions"))
        check("P1 原有地点仍在", any(w["name"] == "河口三区" for w in data["world"]["locations"]),
              data["world"]["locations"])

        lu = next(c for c in data["characters"] if c["name"] == "苏芷")
        check("P1 已有非空字段**不被覆盖**（role 仍是素材归并那版）",
              lu["role"] == "档案室整理员", lu["role"])
        check("P1 已有非空 traits 不被覆盖", lu["traits"] == ["记事极细"], lu["traits"])

        fm = next(c for c in data["characters"] if c["name"] == "周砚清")
        check("P1 空字段被补全（role 从 vault 补齐）", fm["role"] == "巡夜人", fm["role"])

        zhou = next(c for c in data["characters"] if c["name"] == "老赵")
        check("P1 locked 条目完全不碰（role 未变）", zhou["role"] == "巡夜人", zhou["role"])
        check("P1 locked 条目的空字段也不补（traits 仍空）",
              zhou.get("traits") in ([], None), zhou.get("traits"))
        check("P1 locked 跳过被统计", "老赵" in st["skipped_locked"], st["skipped_locked"])

        check("P1 分歧被记录（苏芷 role 两个说法）",
              any(c["name"] == "苏芷" and c["field"] == "role" for c in st["conflicts"]),
              st["conflicts"])
        cp = tmp / "data" / "setting" / "vault_conflicts.json"
        check("P1 vault_conflicts.json 落盘", cp.exists())
        if cp.exists():
            saved = json.loads(cp.read_text(encoding="utf-8"))
            check("P1 冲突带双方出处",
                  all(v.get("file") for c in saved["conflicts"] for v in c["values"]),
                  saved["conflicts"][:1])

        hist = sorted((tmp / "data" / "setting" / "history").glob("setting_v*.json"))
        check("P1 合并前有备份", bool(hist), hist)
        check("P1 meta 记录了合并模式", data["meta"].get("last_merge_mode") == "merge",
              data["meta"])
        check("P1 meta 保留原有 source 字段", data["meta"].get("source") == "stage1",
              data["meta"])

        # 幂等：再合并一次不该重复追加
        def run_again():
            import os
            cwd = os.getcwd()
            os.chdir(tmp)
            try:
                return OI.merge_setting_from_vault(None, str(sp),
                                                   "data/setting/vault_conflicts.json")
            finally:
                os.chdir(cwd)
        st2 = with_stub(run_again)
        data2 = json.loads(sp.read_text(encoding="utf-8"))
        check("P1 二次合并幂等（角色数不变）",
              len(data2["characters"]) == len(data["characters"]),
              (len(data["characters"]), len(data2["characters"])))
        check("P1 二次合并不再新增", not st2["added"], st2["added"])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def case_merge_broken():
    print("\n[P2] 设定集坏了 → 明确报错，不写坏文件")
    tmp = Path(tempfile.mkdtemp())
    try:
        p = tmp / "bad.json"
        p.write_text("{ 不是 JSON", encoding="utf-8")
        import os
        cwd = os.getcwd()
        os.chdir(tmp)
        try:
            try:
                OI.merge_setting_from_vault(None, str(p), "conf.json")
                raised = ""
            except ValueError as e:
                raised = str(e)
        finally:
            os.chdir(cwd)
        check("P2 坏 JSON 抛 ValueError（带原因）", bool(raised) and "解析失败" in raised, raised)
        check("P2 原文件没被改写", p.read_text(encoding="utf-8") == "{ 不是 JSON")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ====================================================================== P3
def case_brief():
    print("\n[P3] 大纲阶段注入：设定集摘要")
    tmp, sp = sandbox()
    try:
        r = SB.build(str(sp))
        b = r["block"]
        check("P3 无错误", not r["error"], r["error"])
        check("P3 角色段在", "### 角色" in b and "苏芷" in b, b[:200])
        check("P3 性格被内联", "记事极细" in b, b[:400])
        check("P3 地点势力段在", "### 地点 / 势力" in b and "河口三区" in b, b[:400])
        check("P3 伏笔段在（大纲必须看到）", "### 伏笔" in b and "怀表的来历" in b, b[:600])
        check("P3 时间线段在", "### 时间线" in b and "封锁开始" in b, b[:600])
        check("P3 locked 有标记", "【locked】" in b, b[:300])
        check("P3 明确叫模型别再去逐条读 setting.json", "不要" in b and "setting.json" in b)

        # 预算硬裁
        r2 = SB.build(str(sp), budget=120)
        check("P3 超预算被裁", r2["stats"]["trimmed"] > 0, r2["stats"])
        check("P3 裁掉多少行**写出来**（不静默）", "未内联" in r2["block"], r2["block"][-200:])
        check("P3 裁后仍在预算内（含提示行）",
              len(r2["block"]) <= 120 + 120, len(r2["block"]))

        # 缺失 / 坏 JSON
        r3 = SB.build(str(tmp / "nope.json"))
        check("P3 设定集缺失 → error 且不抛", bool(r3["error"]) and r3["block"] == "", r3)
        bad = tmp / "bad.json"
        bad.write_text("{oops", encoding="utf-8")
        r4 = SB.build(str(bad))
        check("P3 坏 JSON → error 且不抛", bool(r4["error"]), r4)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def case_brief_dedup():
    print("\n[P4] vault 补充词条去重（已在设定集里的不再列一遍）")
    tmp, sp = sandbox()
    try:
        old = None
        try:
            import obsidian_bridge
            old = obsidian_bridge.scan_vault
            obsidian_bridge.scan_vault = lambda vp=None: {
                "characters": [{"name": "苏芷", "snippet": "已在设定集里"},
                               {"name": "阿岚", "snippet": "码头记账的年轻人"}],
                "world": [{"name": "旧码头", "snippet": "涨潮时淹掉半截", "type": "地点"}],
            }
            r = SB.build(str(sp), vault_path=str(tmp))
        finally:
            if old is not None:
                obsidian_bridge.scan_vault = old
        b = r["block"]
        check("P4 vault 补充段出现", "尚未归并" in b, b[-300:])
        check("P4 已在设定集的名字不再列（苏芷）",
              b.count("苏芷") == 1, [l for l in b.splitlines() if "苏芷" in l])
        check("P4 新词条被列出（阿岚）", "阿岚" in b, b[-300:])
        check("P4 统计 vault 补充条数", r["stats"]["vault_extra"] >= 1, r["stats"])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ====================================================================== P3d
# 2026-12-02：`stage1_consolidate` 产出的是 **dict**（真实形态），
# 而 P3 的夹具一直是字符串 —— 于是"`str(dict)` 渲染成 Python 字面量、
# 把摘要预算吃光、时间线一条都进不去"这条缺陷，跑绿了整整一个多月。
# 这里用**真实 dict 形态**重建一次，并钉住三件事：
#   ① 渲染出来是人话，不是 `{'id': ...}`；
#   ② 30 条伏笔 + 28 条时间线在默认预算下**一条都不少**（这是修复的目标）；
#   ③ 确实要裁的时候，提示行**点名**是哪一段被裁的。
#: 夹具的 trait 池：整句、每条约 35~50 字（真书实测就是这个量级）
_TRAIT_POOL = [
    "话少，但不是不爱说话——说话前先想这一句能不能收回，他说过“话讲出去就收不回”",
    "不解释来处：入境时身上只有一块白盐、一只空木箱和一句话，那句话他不肯说",
    "守约近乎固执：老太太说不许听，他就真的没有听，事后也没有补问",
    "冷面而周到：那人听完跪下，他没有扶，只是把门帘放下来挡了风",
    "被问到“你自己想不想存”时不回答；心里说的话进不了石头，也进不了索引",
    "判断链每一环都对，缺的是最后一问“我拦得住吗”",
]

_NAMES = ["岑砚", "矢车", "糜生", "段饵", "祁雉",
          "阿箬", "老太太", "闻老栓", "纪三娘", "祝听澜"]

DICT_SETTING = {
    # 10 个角色、每个 6 条整句 trait —— **按作者真书实测体量构造**。
    # 这一点是判据有效性的关键：夹具做轻了（比如只放 1 个角色），
    # 旧代码也塞得进预算，"时间线被裁光"根本复现不出来，用例就是假绿。
    "characters": [
        {"id": "c%03d" % i,
         "name": _NAMES[i - 1],
         "role": "身份第 %d 号：能压声的人／检票员／盐商／授时司主事／听差的" % i,
         "traits": list(_TRAIT_POOL),
         "relations": [{"to": "矢车", "type": "隔一道矮墙的邻居；她向他申请过叠景算力"},
                       {"to": "祁雉", "type": "三次会面的诘问者；他三次都没答上同一个问题"},
                       {"to": "糜生", "type": "替他担保立契的盐商；合作，也互相提防"}],
         "source": "素材卡"}
        for i in range(1, 11)
    ],
    "world": {"locations": [
        {"name": "盐埕%d" % i, "desc": "渡口税关所在，夜航船最后一班从这里发船"}
        for i in range(1, 37)
    ]},
    # 30 条伏笔。**长度按作者真书实测**：summary 约 100 字、整条 str() 约 183 字。
    "plot_fragments": [
        {"id": "f%03d" % i,
         "source": "《枕流夜航》暂定大纲" if i % 2 else "小说碎片2031-%d" % i,
         "summary": ("第 %d 条伏笔：夜航船最后一班不载客，只载封好的声音。"
                     "老太太把这句存进石头，条件是不许他念出来，他照做了；"
                     "三个月后孙子找上门，说家里所有石头半夜都在重复同一句话。") % i,
         "status": "unused"}
        for i in range(1, 31)
    ],
    # 28 条时间线：event 约 43 字；第 3 条带 151 字的 merge_note（真实最长形态）
    "timeline": [
        {"event": "第 %d 件事：穗历 %d 年冬，封锁开始，渡口只留一班夜航。" % (i, 930 + i),
         "year": 930 + i,
         "year_text": "穗历" if i != 1 else "换算关系存在三种说法",
         "locked": (i == 2),
         "source": "渡口巡检交接班记录",
         "merge_note": ("三说并存，未裁决：①大纲说穗历元年即渡口历二十年；"
                        "②名词表说穗历＝渡口历减 19，即穗历 941 等于渡口历 960；"
                        "③小说碎片主张换算要加 38 而不是加 19") if i == 3 else ""}
        for i in range(1, 29)
    ],
}

#: world 四个桶各放一条，用来钉“四桶都要进摘要”。
#: 2026-12-02 修的真缺陷：原先只收 locations / factions，
#: 作者真书 world 里 magic_system 11 条 + items 16 条**从没进过大纲**。
DICT_SETTING["world"]["factions"] = [{"name": "拾穗厅", "desc": "管叠景存档的官署"}]
DICT_SETTING["world"]["magic_system"] = [{"name": "存声", "desc": "把一句话压进石头"}]
DICT_SETTING["world"]["items"] = [{"name": "读数图", "desc": "把机关齿位换算成数字的铜盘"}]


def _count_lines(block, prefix):
    return len([l for l in block.splitlines() if l.startswith(prefix)])


def case_brief_dict_form():
    print("\n[P3d] 真实 dict 形态（stage1 的实际产物）")
    tmp = Path(tempfile.mkdtemp())
    try:
        p = tmp / "setting.json"
        p.write_text(json.dumps(DICT_SETTING, ensure_ascii=False), encoding="utf-8")

        r = SB.build(str(p))
        b = r["block"]

        # ① 不能把 Python 字面量喂给模型
        check("P3d 伏笔渲染成人话，不是 {'id': ...} 字面量",
              "'id':" not in b and "'summary':" not in b,
              [l for l in b.splitlines() if "'id':" in l][:1])
        check("P3d 时间线渲染成人话（event 字段被抽出）",
              "'event':" not in b and "穗历 931 年冬" in b,
              b[b.find("### 时间线"):][:200])

        # ② 默认预算下**每一条都要真的在 block 里**（不是统计数字好看）
        #    这是本次修复的目标，也是旧代码必然失败的地方 ——
        #    旧代码下两段合计约 11.5k 字，8000 预算装不下，时间线被裁到 0 条。
        check("P3d 30 条伏笔**在正文里**数得出来",
              _count_lines(b, "- 第 1 条伏笔") == 1
              and _count_lines(b, "- 第 30 条伏笔") == 1,
              _count_lines(b, "- 第 "))
        check("P3d 28 条时间线**在正文里**数得出来（修复前是 0 条）",
              _count_lines(b, "- 第 28 件事") == 1,
              [l for l in b.splitlines() if "件事" in l][-2:])
        check("P3d 默认预算下没有任何一段被裁",
              r["stats"]["trimmed"] == 0 and not r["stats"].get("dropped_sections"),
              (r["stats"]["trimmed"], r["stats"].get("dropped_sections")))
        check("P3d 角色与地点一条不少",
              _count_lines(b, "- 【locked】") + _count_lines(b, "- 岑砚") >= 1
              and "盐埕36" in b,
              (_count_lines(b, "- "), "盐埕36" in b))
        # world 四个桶都要进摘要。2026-12-02：原先只收 locations / factions，
        # 真书里 magic_system 11 条 + items 16 条从没进过大纲（同一个病：做了一半）。
        check("P3d world 四桶齐全（地点/势力/规则/物品）",
              all(t in b for t in ("盐埕36", "拾穗厅", "存声", "读数图")),
              [t for t in ("盐埕36", "拾穗厅", "存声", "读数图") if t not in b])
        check("P3d world 段标题写明四类（不是只写“地点 / 势力”）",
              "地点 / 势力 / 规则 / 物品" in b, b[b.find("### "):][:80])

        # ③ 分歧与 locked 必须被带出来（大纲最该看见"这里有两说"）。
        #    merge_note 限 60 字：一句"三说并存，未裁决：①…②…"就够点出问题，
        #    全文留在 setting.json 里（任务书本来就有 path_setting）。
        #    断言钉的是**"分歧被点名"**，不是"全文一字不漏"——后者会撑爆预算。
        check("P3d merge_note 分歧被点名（但限长，不贴全文）",
              "未裁决" in b and "①大纲说穗历元年" in b,
              b[b.find("### 时间线"):][:400])
        check("P3d year_text 多说法被带到正文", "三种说法" in b, b[-400:])
        check("P3d locked 时间线标出来", "locked" in b[b.find("### 时间线"):],
              b[b.find("### 时间线"):][:200])

        # ④ 性格/关系要限量：单角色行不能到 200 字。
        #    真书修复前是 2105 字/10 行 = 平均 210 字（限长前实测 245），
        #    修后实测 max 174 / 平均 113。阈值取 190 —— 低于修复前的 210，
        #    又给真实数据留了余量。
        char_lines = [l for l in b.splitlines()
                      if l.startswith("- ") and "身份第" in l]
        check("P3d 单角色行不超过 190 字（trait/关系限长生效）",
              char_lines and max(len(l) for l in char_lines) <= 190,
              [len(l) for l in char_lines][:5])
        check("P3d trait 被限到 2 条并说明还有几条未展开",
              "另有 4 条未展开" in b, b[b.find("### 角色"):][:400])
        # 2026-12-02：内部计数措辞不许漏进给模型的文本（原先会渲染成"…、等 4 条"）
        check("P3d 不把内部计数写进给模型的文本（无“等 N 条”）",
              "等 4 条" not in b and "等 6 条" not in b, b[b.find("### 角色"):][:400])

        # ⑤ 真裁的时候要点名哪一段
        r2 = SB.build(str(p), budget=1200)
        ds = r2["stats"].get("dropped_sections") or []
        check("P3d 超预算被裁", r2["stats"]["trimmed"] > 0, r2["stats"])
        check("P3d 提示行点名**哪一段**被裁",
              "被裁" in r2["block"] and any(
                  lab in r2["block"] for lab in ("伏笔", "时间线", "角色", "地点势力")),
              r2["block"][-200:])
        check("P3d dropped_sections 有结构（段名 + 行数）",
              bool(ds) and all(isinstance(x, tuple) and len(x) == 2 for x in ds), ds)
        check("P3d 裁后仍在预算内（含提示行）",
              len(r2["block"]) <= 1200 + 200, len(r2["block"]))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def case_merge_root_aware():
    print("\n[P5] 合并写盘跟着项目根走（不按进程 cwd）＋ 多库源（2026-12-06）")
    tmp = Path(tempfile.mkdtemp())
    try:
        (tmp / "data" / "setting").mkdir(parents=True)
        sp = tmp / "data" / "setting" / "setting.json"
        sp.write_text(json.dumps(SETTING, ensure_ascii=False, indent=2), encoding="utf-8")
        cp = tmp / "data" / "setting" / "vault_conflicts.json"

        # ① 全程绝对路径、**不 chdir**：旧实现会把备份写进进程 cwd 的 data/setting/history
        st = OI.merge_setting_from_vault(
            None, str(sp), str(cp),
            vault_data={
                "characters": [
                    {"name": "阿岚", "role": "码头记账的", "source": "vault",
                     "path": "辅库/人物/阿岚.md", "vault": "辅库",
                     "vault_path": "E:/别的库"},
                ],
                "world": [],
            })
        hist = sorted((tmp / "data" / "setting" / "history").glob("setting_v*.json"))
        check("P5 备份落在**设定集同目录**的 history/（不是进程 cwd）",
              bool(hist), hist)
        data = json.loads(sp.read_text(encoding="utf-8"))
        entry = next((c for c in data["characters"] if c["name"] == "阿岚"), {})
        check("P5 vault_data 的新条目被合并进来", bool(entry), data["characters"])
        check("P5 新增条目剥掉扫描层字段（不带 vault / vault_path）",
              "vault" not in entry and "vault_path" not in entry, entry)
        check("P5 新增条目补 llm_inferred=false（docstring 承诺过）",
              entry.get("llm_inferred") is False, entry)
        check("P5 timeline / plot_fragments 仍然一字不动",
              data["timeline"] == SETTING["timeline"]
              and data["plot_fragments"] == SETTING["plot_fragments"], data.get("timeline"))

        # ② merge_vault_into_setting：未绑库 → 可行动的 ValueError（界面拿它当 400 原话）
        import obsidian_bridge as OB
        old = (OB.is_vault_configured, OB.scan_vault_multi, OB.get_vault_path)
        try:
            OB.is_vault_configured = lambda: False
            try:
                OI.merge_vault_into_setting(root=tmp)
                raised = ""
            except ValueError as e:
                raised = str(e)
            check("P5 未绑库时报 ValueError 且指名去哪绑",
                  "还没绑定设定库" in raised and "设置" in raised, raised)

            # ③ 已绑库 → 用 scan_vault_multi（与写作同一份源），写进 root
            root2 = Path(tempfile.mkdtemp())
            try:
                (root2 / "data" / "setting").mkdir(parents=True)
                OB.is_vault_configured = lambda: True
                OB.get_vault_path = lambda: tmp
                OB.scan_vault_multi = lambda: {
                    "characters": [{"name": "测试库角色", "role": "库里的",
                                    "source": "vault", "path": "人物/测试库角色.md",
                                    "vault": "主库", "vault_path": str(tmp)}],
                    "world": [],
                    "meta": {"vault_model": "multi",
                             "conflicts": [{"name": "甲", "kept": "主库", "dropped": "辅库"}],
                             "vaults": [{"name": "主库", "characters": 1}],
                             "dead_roots": []},
                }
                st2 = OI.merge_vault_into_setting(root=root2)
                sp2 = root2 / "data" / "setting" / "setting.json"
                check("P5 新建书路径：设定集由零建起来", sp2.is_file())
                d2 = json.loads(sp2.read_text(encoding="utf-8")) if sp2.is_file() else {}
                check("P5 建出来的设定集含库条目",
                      any(c.get("name") == "测试库角色" for c in d2.get("characters") or []),
                      d2.get("characters"))
                check("P5 回报带库间同名覆盖（只报告、不写进设定集）",
                      st2["vault_conflicts"] and "辅库" in str(st2["vault_conflicts"]),
                      st2["vault_conflicts"])
                check("P5 回报带统计（added_count / kept_fragments）",
                      st2["added_count"] == 1 and st2["kept_fragments"] == 0, st2)
            finally:
                shutil.rmtree(root2, ignore_errors=True)

            # ④ 库里一条都扫不到 + 书里本来没有设定集 → **不写空文件**
            #    （stage1 有“无素材但已有设定集 → 复用”的短路，空文件会让新书静默跳过阶段1）
            root3 = Path(tempfile.mkdtemp())
            try:
                OB.scan_vault_multi = lambda: {
                    "characters": [], "world": [], "timeline": [],
                    "meta": {"vault_model": "multi", "vaults": [],
                             "conflicts": [], "dead_roots": []},
                }
                st3 = OI.merge_vault_into_setting(root=root3)
                sp3 = root3 / "data" / "setting" / "setting.json"
                check("P5 库里没条目时**不生成空设定集**（不骗 stage1 复用）",
                      not sp3.exists(), sp3)
                check("P5 回报 empty_source=True（界面据此说清原因）",
                      st3.get("empty_source") is True, st3)
            finally:
                shutil.rmtree(root3, ignore_errors=True)
        finally:
            (OB.is_vault_configured, OB.scan_vault_multi, OB.get_vault_path) = old
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    print("=" * 62)
    print("  设定库闭环自检（docs/收口台账-20261019.md 三·设定库闭环）")
    print("=" * 62)
    case_merge()
    case_merge_broken()
    case_brief()
    case_brief_dict_form()
    case_brief_dedup()
    case_merge_root_aware()
    print("\n" + "=" * 62)
    print("  通过 %d / 失败 %d" % (len(PASS), len(FAIL)))
    for f in FAIL:
        print("   x " + f)
    print("=" * 62)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
