# -*- coding: utf-8 -*-
"""写前问询台（briefing）：把“用户想要什么故事”问出来，锁成存档。

## 要治的病

2026-12-01 的调研结论：同类产品**生成前都先查规格库**（Sudowrite 每次都查 Story Bible），
AI 不自猜、只照规格。墨坊原来的入口是 `materials/raw/` —— **没素材就一步都走不了**：
`stage1` 直接报 "materials/raw 为空"。而"用户还没写素材、但已经想清楚要什么故事"
是完全正常的状态。

## 这一层做什么（**只做数据，不做界面**）

界面形态（独立页签 / 塞进新建向导 / 别的）**尚未定论**，所以本模块**不碰 UI**，
只提供三个确定性能力：

| 能力 | 谁用 |
|---|---|
| `questionnaire()` 读题面 | 任何前端 / CLI / 外部 Agent |
| `save_spec()` 存答案 | 同上（带备份 + 回读校验） |
| `spec_to_setting()` 规格书 → setting.json | 流水线（**零 token**，不需要模型） |

三者都零 token、不联网、不调模型。

## 为什么产物是 `setting.json` 而不是新开一个阶段

实测（2026-12-02）：`stage1_consolidate.run_stage` 在
“`materials/raw` 为空 + 已有有效 `setting.json`”时**本来就直接空转通过**
（`return True, "stage1 跳过（无素材，复用设定集）"`），随后 stage2/3/4 全部正常。
所以**不需要新增阶段、不需要动 `orchestrator.STAGES`**（那要改 20 处硬编码
的 `1..8`），把规格书写成 setting.json 就够了 —— 复用既有断点续跑与审批门。

## 三条铁律

1. **只写已采用（selected）的分支**。`idea`（待选）与 `dropped`（弃用）只进
   `_meta.spec` 决策记录，**不进正典** —— AI 无权替用户拍板。
2. **未答的题留白**，不替用户编一个默认值。缺哪题就在 spec 里缺哪题。
3. **人设五字段全进 traits**（动机/语气/缺陷/话多），不改 setting schema ——
   `utils.setting_schema.normalize_character` 本来就认 traits，stage4 直接能抽。

## 文件位置

    data/spec/spec.json          规格书（书内数据，随书归档，不进 Git）
    data/spec/history/*.json     每次保存的旧版（留最近 10 份）
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from utils.file_io import read_text, write_text

SPEC_PATH = Path("data") / "spec" / "spec.json"
HISTORY_DIR = Path("data") / "spec" / "history"
MAX_HISTORY = 10

#: 三层（第一层整本项目基本不变；第三层换作品重答）
LAYERS = (
    {"id": "L1", "name": "第一层 · 基调与叙事", "desc": "这类答案整个项目期间基本不变"},
    {"id": "L2", "name": "第二层 · 你和 AI 的分工", "desc": "你改到什么程度、AI 送到什么程度"},
    {"id": "L3", "name": "第三层 · 本作专属", "desc": "只对这一部成立，换作品重答"},
)

#: 题面。每题**必须带 `accept`**（这一题怎么验）—— 没有验收判据的题 = 问了白问，
#: 这是 `questionnaire_lint` 对问卷的既有要求，这里沿用。
#:
#: 选项的 `t` 是要写进规格书的**结论**，`d` 是解释，`ref` 是参照物（可不给）。
QUESTIONS = (
    # ---------------- 第一层 ----------------
    {"id": "q_tone", "layer": "L1", "q": "整体基调", "meta": "整本书的情绪底色",
     "opts": [
         {"t": "冷峻克制", "d": "情绪藏在动作和物件里，极少直接抒情"},
         {"t": "热烈滚烫", "d": "情感浓度拉满，句子带温度"},
         {"t": "悲悯厚重", "d": "大的命运感，个人在时代里的挣扎"},
         {"t": "轻盈通透", "d": "举重若轻，苦事也写出笑意"},
     ],
     "accept": "抽查任一段：没有直接抒情句却仍能读出情绪 = 对"},
    {"id": "q_pov", "layer": "L1", "q": "叙事视角", "meta": "用谁的眼睛看",
     "opts": [
         {"t": "第一人称", "d": "“我”贴身叙述，读者共感最强"},
         {"t": "第三人称限知", "d": "贴一个人物，信息差可控"},
         {"t": "第三人称全知", "d": "上帝视角，群像多线好编排"},
         {"t": "多视角轮转", "d": "每章换眼睛，章节感强"},
     ],
     "accept": "抽查视角一致性：全书无视角溜号段 = 对"},
    {"id": "q_tense", "layer": "L1", "q": "时态", "meta": "中文小说一般默认过去叙述",
     "opts": [
         {"t": "过去叙述（默认）", "d": "“他推门进去”——最常规"},
         {"t": "现在时叙述", "d": "沉浸感强，难度高"},
     ],
     "accept": "抽查时态全文一致 = 对"},
    {"id": "q_grain", "layer": "L1", "q": "交稿颗粒", "meta": "一次写多少、以什么单位验收",
     "opts": [
         {"t": "按章（3000-5000 字）", "d": "一章一交，一章一验收"},
         {"t": "按场景（1000-2000 字）", "d": "更小步快跑，错也错得小"},
         {"t": "按卷（2-3 万字）", "d": "大批量，适合成熟流水线"},
         {"t": "按需混合", "d": "关键章小步、过渡章大批"},
     ],
     "accept": "交稿单位与所选一致；验收逐单位过 = 对"},
    {"id": "q_bound", "layer": "L1", "q": "内容边界", "meta": "什么永远不写",
     "opts": [
         {"t": "无额外边界", "d": "题材内不受限"},
         {"t": "另行说明", "d": "在自由作答里写清"},
     ],
     "accept": "产物中出现越界内容 = 一票否决"},
    # ---------------- 第二层 ----------------
    {"id": "q_rw", "layer": "L2", "q": "你打算改到什么程度",
     "meta": "这题定 AI 的出厂线——先说好，免得拿草稿浪费你的手",
     "opts": [
         {"t": "AI 出整稿，我改句子", "d": "成品达能用标准，你的工序只剩精修"},
         {"t": "AI 出坯，我大改", "d": "结构搭好，文字你重写"},
         {"t": "AI 只出片段灵感", "d": "卡片/清单式供料，成文全归你"},
     ],
     "accept": "重写率实测 ≤ 你给的目标数（拿真稿走全流程测出）"},
    {"id": "q_touch", "layer": "L2", "q": "人工介入点", "meta": "哪些节点必须停下等你",
     "opts": [
         {"t": "大纲节点必停", "d": "情节走向改动前不先斩后奏"},
         {"t": "人物重大决定必停", "d": "角色生死/立场反转先问"},
         {"t": "成品出门前抽检", "d": "过程不管，出门把门"},
         {"t": "全程只看日志", "d": "信任流水线，异常才叫人"},
     ],
     "accept": "所选节点清单落规格书；流水线在对应点停下等确认 = 对"},
    {"id": "q_style", "layer": "L2", "q": "文风参照", "meta": "AI 学谁说话",
     "opts": [
         {"t": "无参照，现场调", "d": "先试写短样，你点头再铺开"},
         {"t": "我自己的改稿", "d": "以你终稿为正例基准"},
         {"t": "指定作家", "d": "在自由作答里写名字和代表作"},
     ],
     "accept": "抽段对比参照样本：腔调可辨认同源 = 对"},
    {"id": "q_log", "layer": "L2", "q": "过程留痕", "meta": "写的时候留什么账",
     "opts": [
         {"t": "决策日志全留", "d": "每步开工/验证/返工落一行"},
         {"t": "只留异常", "d": "出问题才记，省噪音"},
         {"t": "不留", "d": "只要成品"},
     ],
     "accept": "所选留痕项在产物目录里实际存在 = 对"},
    {"id": "q_lang", "layer": "L2", "q": "语言底线", "meta": "对 AI 产出的语言要求",
     "opts": [
         {"t": "说人话，禁黑话", "d": "不用术语堆砌，不用 AI 腔"},
         {"t": "书面语放开", "d": "文学腔允许，修辞不设限"},
         {"t": "分场合", "d": "叙述放、对话收"},
     ],
     "accept": "随机抽 10 句给读者盲测：0 句被认出 AI 腔 = 对"},
    # ---------------- 第三层 ----------------
    {"id": "q_density", "layer": "L3", "q": "主线密度", "meta": "本作推进节奏",
     "opts": [
         {"t": "高压快推", "d": "每章必推进，无水章节"},
         {"t": "呼吸节奏", "d": "三章进一章歇，张弛有度"},
         {"t": "慢热深铺", "d": "前十章埋根，后程收割"},
     ],
     "accept": "任意连读 3 章至少 2 章有不可移除的推进 = 对"},
    {"id": "q_hook", "layer": "L3", "q": "章末钩子", "meta": "断在哪儿",
     "opts": [
         {"t": "每章必留钩", "d": "章末悬置率 100%"},
         {"t": "卷末大钩即可", "d": "章内允许自然收束"},
         {"t": "不刻意", "d": "内容到了自然想读下章"},
     ],
     "accept": "随机抽 5 个章末，钩子存在比例符合所选 = 对"},
    {"id": "q_emo", "layer": "L3", "q": "感情线权重", "meta": "本作的感情线配比",
     "opts": [
         {"t": "感情即主线", "d": "言情式骨架"},
         {"t": "感情为辅线", "d": "有分量但不喧宾"},
         {"t": "几乎无感情线", "d": "纯事件驱动"},
     ],
     "accept": "感情戏占比与所选档位偏差 ≤10% = 对"},
    {"id": "q_ratio", "layer": "L3", "q": "冲突/日常配比", "meta": "战斗、对话、日常的配比",
     "opts": [
         {"t": "冲突为主", "d": "7:3，高压作品"},
         {"t": "均衡", "d": "5:5，标准商业节奏"},
         {"t": "日常为主", "d": "3:7，氛围流作品"},
     ],
     "accept": "抽查 20 段归类，配比与所选偏差 ≤15% = 对"},
    {"id": "q_start", "layer": "L3", "q": "起点状态", "meta": "从哪儿开写",
     "opts": [
         {"t": "从大纲全成型开始", "d": "先齐规格再动笔"},
         {"t": "先试写第一章", "d": "写了才知道要什么，再回填规格"},
         {"t": "半成品续写", "d": "已有稿子接着推"},
     ],
     "accept": "开工前规格书签字（或试写豁免）记录存在 = 对"},
)

#: 人设卡上“话多程度”三档（SillyTavern 群聊的 Talkativeness 简化版）。
#: 为什么要有：群像戏里"谁抢话谁沉默"是人设的一部分，不写就全靠模型即兴。
TALK_LEVELS = ("抢话", "适中", "沉默")

#: 实体分类 → setting.json 的 world 桶。与 `setting_brief.WORLD_BUCKETS`、
#: `stage4_writing._extract_world_context` 的 buckets 同口径。
ENTITY_BUCKETS = {
    "地点": "locations",
    "场景": "locations",
    "组织": "factions",
    "势力": "factions",
    "规则": "magic_system",
    "物品": "items",
}

#: 剧情分支四态。**只有 selected 会写进正典**。
BRANCH_STATES = ("idea", "selected", "dropped", "written")


# ---------------------------------------------------------------- 读写

def spec_path(root=None):
    return (Path(root) if root else Path(".")) / SPEC_PATH


def load_spec(root=None):
    """读规格书。没有 = **正常状态**（还没开始答），返回 None 而不是报错。"""
    p = spec_path(root)
    if not p.is_file():
        return None
    try:
        data = json.loads(read_text(p))
    except Exception:                                          # noqa: BLE001
        return None
    return data if isinstance(data, dict) else None


def _backup(p, root=None):
    if not p.is_file():
        return ""
    d = (Path(root) if root else Path(".")) / HISTORY_DIR
    d.mkdir(parents=True, exist_ok=True)
    dest = d / ("spec_%s.json" % time.strftime("%Y%m%d_%H%M%S"))
    try:
        dest.write_text(read_text(p), encoding="utf-8")
    except Exception:                                          # noqa: BLE001
        return ""
    for old in sorted(d.glob("spec_*.json"))[:-MAX_HISTORY]:
        try:
            old.unlink()
        except OSError:
            pass
    return str(dest)


def _question_ids(genre=""):
    """合法题号集合。**必须含题材题** —— 否则作者答了题材题，保存时被判“未知题号”。"""
    from utils import briefing_bank as bank
    built = bank.build(genre, QUESTIONS)
    return {q["id"] for q in built["questions"]}


def _all_questions(genre=""):
    from utils import briefing_bank as bank
    return bank.build(genre, QUESTIONS)["questions"]


def _all_qmap(genre=""):
    """题号 → 题目。**含题材题**（没给题材时把所有题材题都算进来）。

    为什么“没给题材也全算”：作者可能换了题材后又回来看旧答案，
    旧答案里的题材题不该因为“现在题材不一样了”就消失 —— 那等于吞数据。
    多显示几条的代价，比静默丢掉答案小得多。
    """
    from utils import briefing_bank as bank
    m = {q["id"]: q for q in QUESTIONS}
    if genre:
        _key, pack = bank.match_genre(genre)
        for q in pack:
            m.setdefault(q["id"], q)
        return m
    for pack in bank.GENRE_PACKS.values():
        for q in pack:
            m.setdefault(q["id"], q)
    return m


def save_spec(spec, root=None):
    """保存规格书。返回 (ok, message)。

    校验三条（都是"问与答对不上"会静默出错的地方）：
      - `answers` 里的题号必须真存在（拼错一个字就当没答，用户以为答了）；
      - 每个答案的 `mode` 只能是 pick / custom / veto；
      - `pick` 的 `oid` 必须落在该题选项范围内。
    未答的题**不补默认值** —— 留白是合法状态。

    ⚠️ 2026-12-07：题号校验必须**含题材题**。原来只认固定 15 条，
    作者答了悬疑专项题再保存会被判“未知题号 q_mys_fair” —— 那是把
    新功能直接判死。现在按“通用题 + 所有题材题”的并集校验（不猜题材：
    任何一种题材的题号都算合法，保存时不做题材裁剪）。
    """
    if not isinstance(spec, dict):
        return False, "规格书必须是对象"
    answers = spec.get("answers") or {}
    if not isinstance(answers, dict):
        return False, "answers 必须是对象"
    from utils import briefing_bank as bank
    qmap = {q["id"]: q for q in QUESTIONS}
    for pack in bank.GENRE_PACKS.values():
        for q in pack:
            qmap.setdefault(q["id"], q)
    ids = set(qmap)
    unknown = [k for k in answers if k not in ids]
    if unknown:
        return False, "未知题号：%s（现有 %d 题）" % ("、".join(unknown[:4]), len(ids))
    for qid, a in answers.items():
        if not isinstance(a, dict):
            return False, "%s 的答案必须是对象" % qid
        mode = a.get("mode")
        if mode not in ("pick", "custom", "veto"):
            return False, "%s 的 mode 非法：%r（只能是 pick / custom / veto）" % (qid, mode)
        if mode == "pick":
            oid = a.get("oid")
            n = len(qmap[qid]["opts"])
            if not isinstance(oid, int) or not (0 <= oid < n):
                return False, "%s 的选项号越界：%r（该题 %d 个选项）" % (qid, oid, n)
        if mode == "custom" and not str(a.get("text") or "").strip():
            return False, "%s 选了“自己写”，但没写内容" % qid

    p = spec_path(root)
    backup = _backup(p, root)
    p.parent.mkdir(parents=True, exist_ok=True)
    body = json.dumps(spec, ensure_ascii=False, indent=2) + "\n"
    try:
        write_text(p, body)
    except Exception as e:                                     # noqa: BLE001
        return False, "写入失败：%s" % str(e)[:160]
    try:
        if read_text(p) != body:
            return False, "写入后回读不一致（已留备份 %s）" % (backup or "无")
    except Exception as e:                                     # noqa: BLE001
        return False, "写入后回读失败：%s" % str(e)[:160]
    # 总题数按**这份答案里出现的题材题 + 通用题**算 —— 固定写 len(QUESTIONS)
    # 会让“答了 3 题 / 共 50 题”显示成“共 15 题”，作者以为漏答了。
    _total = len(QUESTIONS) + sum(
        1 for k in answers if k not in {q["id"] for q in QUESTIONS})
    return True, "已保存（%d 题已答 / 共 %d 题）%s" % (
        len(answers), _total, ("；旧版备份：" + backup) if backup else "")


# ---------------------------------------------------------------- 规格书 → setting.json

#: brain 字段 → 人话标题。顺序即渲染顺序。
#: `source` 之类的内部键不在表里就不渲染（不把内部字段名漏给作者）。
_BRAIN_LABELS = (
    ("premise", "一句话内核"),
    ("genre", "类型"),
    ("audience", "写给谁"),
    ("rules", "必须做到"),
    ("taboos", "绝不出现"),
    ("voice", "语言风格"),
    ("plant", "要埋的伏笔"),
    ("payoff", "要回收的伏笔"),
    ("authority", "裁判源"),
)


def _brain_section(brain):
    """把 `spec["brain"]` 渲染成人读的 Markdown（2026-12-02）。

    为什么要单开一个函数而不是 `str(brain)`：后者会把
    `{'premise': '', 'genre': '', 'rules': ['写作讨论：x｜y']}` 原样贴进规格书，
    作者看到的是内部字段名和 Python 语法 —— 这不是"未整理"，是**没做**。
    """
    out = []
    for key, label in _BRAIN_LABELS:
        v = brain.get(key)
        if isinstance(v, (list, tuple)):
            items = [str(x).strip() for x in v if str(x).strip()]
            if not items:
                continue
            out.append("- **%s**：" % label)
            for it in items:
                out.append("  - %s" % it)
        else:
            s = str(v or "").strip()
            if not s:
                continue
            out.append("- **%s**：%s" % (label, s))
    if not out:
        return []
    return ["", "### 故事内核（来自写作讨论 / 脑暴）", ""] + out + [""]


def _answer_text(qid, answer, qmap):
    """把一条答案翻成人读的结论（规格书正文用）。未答 / 否决都如实写。"""
    q = qmap[qid]
    if answer.get("mode") == "veto":
        return "否决——写作时此题留白待定"
    if answer.get("mode") == "custom":
        return "“%s”（用户原句）" % str(answer.get("text") or "").strip()
    opt = q["opts"][answer["oid"]]
    return "%s——%s" % (opt["t"], opt["d"])


def spec_to_markdown(spec):
    """规格书正文（.md，人读）。**未答的题不编造**，直接写"未答"。

    ⚠️ 2026-12-07：题号与渲染都按**通用 + 题材**的并集 ——
    原来只遍历固定 15 条，作者答了题材题在规格书里**一个字都不显示**（等于白答）。
    题材取 spec["genre"]（没记就取 _meta 里的；都没有就把所有题材题都算进来，
    宁可多显示几条，也不要静默吞掉答案）。
    """
    qmap = _all_qmap(spec.get("genre") or (spec.get("_meta") or {}).get("genre"))
    answers = spec.get("answers") or {}
    plan = spec.get("plan") or {}

    lines = ["# 故事规格书", "",
             "> 写前问询台的产物 · 生成端唯一输入 · 每题自带验收判据 · "
             "只有“已采用”的分支会进正典", ""]

    lines += ["## 一、方案底子", ""]
    lines.append("- **方案**：%s" % (plan.get("title") or "未选"))
    if plan.get("tags"):
        lines.append("- **标签**：%s" % "、".join(plan["tags"]))
    # ⚠️ `spec["brain"]` 是 dict，**不许 `str()` 直接塞进来**（2026-12-02 实测）：
    # 那会在规格书里显示成一整坨 Python 字面量
    # （`{'premise': '', 'genre': '', 'rules': ['写作讨论：…｜…']}`），
    # 用户看不懂，而且把内部字段名（premise/rules/taboos）暴露给了作者。
    # 这与 `setting_brief` 之前那个"dict 当 str 渲染"是同一个病，别再犯第三次。
    brain = spec.get("brain")
    if isinstance(brain, dict) and brain:
        lines += _brain_section(brain)

    _all = _all_qmap(spec.get("genre") or (spec.get("_meta") or {}).get("genre"))
    for layer in LAYERS:
        qs = [q for q in _all.values() if q["layer"] == layer["id"]]
        lines += ["## %s" % layer["name"], "",
                  "> %s" % layer["desc"], ""]
        for q in qs:
            a = answers.get(q["id"])
            if a:
                lines.append("- **%s**：%s" % (q["q"], _answer_text(q["id"], a, qmap)))
            else:
                lines.append("- **%s**：未答（写作时留白，不瞎猜）" % q["q"])
        lines.append("")

    # 人设矩阵
    chars = spec.get("characters") or []
    lines += ["## 五、人物", ""]
    if not chars:
        lines.append("（未填）")
    for c in chars:
        bits = ["身份 %s" % (c.get("role") or "—"),
                "动机 %s" % (c.get("motive") or "—"),
                "语气 %s" % (c.get("tone") or "—"),
                "缺陷 %s" % (c.get("flaw") or "—"),
                "话多 %s" % (c.get("talk") or "适中")]
        lines.append("- **%s**：%s" % (c.get("name") or "？", "｜".join(bits)))
    lines.append("")

    # 剧情分支（四态）
    branches = spec.get("outline") or []
    lines += ["## 六、剧情分支（四态）", ""]
    for st, label in (("selected", "已采用→写"),
                      ("idea", "待选（不写，等你拍）"),
                      ("dropped", "已弃用（留痕不删）"),
                      ("written", "已写")):
        group = [b for b in branches if b.get("st") == st]
        if group:
            lines.append("- **%s**：%s" % (label, " / ".join(
                str(b.get("t") or "?") for b in group)))
    if not branches:
        lines.append("（未填）")
    lines.append("")

    # 设定网络
    ents = spec.get("entities") or []
    lines += ["## 七、设定", ""]
    if not ents:
        lines.append("（未填）")
    for e in ents:
        lines.append("- **%s**（%s）：%s" % (e.get("name") or "?",
                                            e.get("cat") or "—", e.get("desc") or "—"))
    lines.append("")

    lines += ["## 八、验收判据（每题自带）", ""]
    for q in _all.values():
        if q["id"] in answers:
            lines.append("- **%s**：%s" % (q["q"], q["accept"]))
    lines.append("")
    return "\n".join(lines)


def spec_to_setting(spec):
    """规格书 → setting.json。**确定性、零 token**。

    与 `stage1_consolidate.validate_setting` 的契约：四个顶层键必须齐全，
    `characters` 非空。所以哪怕用户一个人物都没填，也要给一条能通过校验的条目 ——
    但**不能编名字**：用 `（待定主角）` 并在 source 里注明来源，让 stage2 知道
    "这书的主角还没定"。
    """
    chars = []
    for i, c in enumerate(spec.get("characters") or [], 1):
        traits = []
        if c.get("motive"):
            traits.append("动机：" + str(c["motive"]))
        if c.get("tone"):
            traits.append("语气：" + str(c["tone"]))
        if c.get("flaw"):
            traits.append("缺陷：" + str(c["flaw"]))
        if c.get("talk") and c["talk"] != "适中":
            traits.append("话多：" + str(c["talk"]))
        chars.append({
            "id": c.get("id") or ("c%03d" % i),
            "name": str(c.get("name") or "").strip(),
            "role": str(c.get("role") or "").strip(),
            "traits": traits,
            "relations": [],
            "records": [],
            "source": "写前问询台",
        })
    # 关系：id → 名字（setting 的消费方按名字匹配）
    id2name = {c["id"]: c["name"] for c in chars}
    for c in spec.get("characters") or []:
        cid = c.get("id")
        target = next((x for x in chars if x["id"] == cid), None)
        if target is None:
            continue
        for r in spec.get("relations") or []:
            other = None
            if r.get("a") == cid:
                other = r.get("b")
            elif r.get("b") == cid:
                other = r.get("a")
            if other:
                target["relations"].append({
                    "to": id2name.get(other, str(other)),
                    "type": str(r.get("type") or ""),
                })

    chars = [c for c in chars if c["name"]]
    if not chars:
        # 一个人名都没填 → 给一条占位（validate_setting 要求 characters 非空），
        # 但名字明确写成待定，不许编一个像真的名字。
        chars = [{"id": "c000", "name": "（待定主角）", "role": "",
                  "traits": [], "relations": [], "records": [],
                  "source": "写前问询台（用户未填人物）"}]

    world = {"locations": [], "factions": [], "magic_system": [], "items": []}
    for e in spec.get("entities") or []:
        key = ENTITY_BUCKETS.get(str(e.get("cat") or ""), "items")
        name = str(e.get("name") or "").strip()
        if not name:
            continue
        world[key].append({"name": name,
                           "desc": str(e.get("desc") or "").strip(),
                           "source": "写前问询台"})

    # 只有 selected 进正典；idea / dropped 只留决策记录
    frags, not_adopted = [], []
    for i, b in enumerate(spec.get("outline") or [], 1):
        title = str(b.get("t") or "").strip()
        if not title:
            continue
        if b.get("st") == "selected":
            frags.append({"id": "f%03d" % i, "source": "写前问询台",
                          "summary": title, "detail": str(b.get("note") or ""),
                          "status": "unused"})
        else:
            not_adopted.append({"title": title, "state": b.get("st"),
                                "note": str(b.get("note") or "")})

    qmap = _all_qmap(spec.get("genre") or (spec.get("_meta") or {}).get("genre"))
    answers = spec.get("answers") or {}

    return {
        "characters": chars,
        "world": world,
        "plot_fragments": frags,
        "timeline": [],
        "_meta": {
            "version": 1,
            "generated_from": [str(SPEC_PATH).replace("\\", "/")],
            "vault_readonly": True,
            "spec": {
                "plan": (spec.get("plan") or {}).get("title"),
                "tags": (spec.get("plan") or {}).get("tags") or [],
                "brain": spec.get("brain") or "",
                # 答案存**结论文本**，不存 oid —— 换一本同样的书，看到的是人话
                "answers": {qid: _answer_text(qid, a, qmap)
                            for qid, a in answers.items() if qid in qmap},
                "acceptance": {qid: qmap[qid]["accept"]
                               for qid in answers if qid in qmap},
                "not_adopted": not_adopted,
            },
        },
    }


def apply_to_setting(spec=None, root=None):
    """规格书 → 写盘 `data/setting/setting.json`。返回 (ok, message, stats)。

    **这是问询台接进流水线的唯一写盘点。** 不走模型、不走 HTTP，
    所以 GUI / CLI / 外部 Agent 都能用同一份实现。
    """
    spec = spec if spec is not None else load_spec(root)
    if not spec:
        return False, "还没有规格书（先答题并保存）", {}
    base = Path(root) if root else Path(".")
    setting = spec_to_setting(spec)
    p = base / "data" / "setting" / "setting.json"
    # 2026-12-02：建目录与备份都包进 try —— 目录不可写（比如路径上有个同名文件）
    # 时必须**返回错误**，不能抛异常。上层（GUI / CLI）要能拿到一句能显示的话；
    # 抛出去的 OSError 在 HTTP handler 里会变成 500 且没有原因。
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
    except Exception as e:                                     # noqa: BLE001
        return False, "建不了目录 %s：%s" % (p.parent, str(e)[:160]), {}
    if p.is_file():
        try:
            _backup(p, root)
        except Exception:                                      # noqa: BLE001
            pass
    body = json.dumps(setting, ensure_ascii=False, indent=2) + "\n"
    try:
        write_text(p, body)
    except Exception as e:                                     # noqa: BLE001
        return False, "写 setting.json 失败：%s" % str(e)[:160], {}
    try:
        back = json.loads(read_text(p))
        if len(back.get("characters") or []) != len(setting["characters"]):
            return False, "写入后回读不一致（人物数对不上）", {}
    except Exception as e:                                     # noqa: BLE001
        return False, "写入后回读失败：%s" % str(e)[:160], {}
    stats = {
        "characters": len(setting["characters"]),
        "world": sum(len(v) for v in setting["world"].values()),
        "fragments": len(setting["plot_fragments"]),
        "answered": len(setting["_meta"]["spec"]["answers"]),
        "total_questions": len(_all_qmap(spec.get("genre"))),
        "not_adopted": len(setting["_meta"]["spec"]["not_adopted"]),
    }
    return True, "已写入 data/setting/setting.json", stats


def questionnaire(genre="", batch=0, batch_size=0):
    """题面（给任何前端 / CLI / 外部 Agent 取）。

    ## 2026-12-07 改：按题材组装 + 分批（S2 + S3）

    原来这里固定 `list(QUESTIONS)`（15 条），于是：
      · S2“推荐 50 题 / 上限 200”落不了地（永远 15）；
      · S3“按题材动态生成”也落不了地（悬疑与奇幻同一张卷）。

    现在：通用 15 题不动（它们的三层骨架已被别的判据依赖），
    题材题从 `briefing_bank.GENRE_PACKS` 追加。
    `genre` 取 `book.genre`；没传就只给通用题 —— **不猜题材**。

    `batch`（从 0 起）+ `batch_size` 用来分页：一次问 50 题没人答完。
    `batch=0` 时第一批是**三层各出几题**（先让人看懂要问什么）。
    返回里带 `batch_count` / `batch_index`，前端据此显示“第 a/b 批”。
    """
    from utils import briefing_bank as bank
    built = bank.build(genre, QUESTIONS)
    qs = built["questions"]
    all_batches = bank.batches(qs, batch_size or bank.BATCH_SIZE)
    idx = max(0, min(int(batch or 0), max(0, len(all_batches) - 1)))
    shown = all_batches[idx] if all_batches else []
    return {"layers": list(LAYERS),
            "questions": qs,
            "page": shown,
            "batch_index": idx,
            "batch_count": len(all_batches),
            "batch_size": batch_size or bank.BATCH_SIZE,
            "talk_levels": list(TALK_LEVELS),
            "entity_buckets": dict(ENTITY_BUCKETS),
            "branch_states": list(BRANCH_STATES),
            "spec_path": str(SPEC_PATH).replace("\\", "/"),
            "genre": str(genre or ""),
            "genre_key": built["genre_key"],
            "general_count": built["general_count"],
            "genre_count": built["genre_count"],
            "total": built["total"],
            "min_total": bank.MIN_TOTAL, "max_total": bank.MAX_TOTAL}
