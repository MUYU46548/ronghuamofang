# -*- coding: utf-8 -*-
"""一致性检查（Python 版）—— 把预制 consistency-linter 的增量规则长进墨坊。

## 为什么是这一份

预制原型是一个独立 Node CLI（见方寸日志 log_20261210073805_2lr4d5）。
评估结论（docs/评估-一致性检查器原型-20261222.md）：10 条规则里 4 条墨坊已有/部分已有、
2 条不适用、3 条与伏笔记录的数据口径不兼容，只有“角色断线”可直接补，
“同章重复句”可补强现有复读检查；用户 2026-12-22 拍板（问卷 consistency-linter-20261222：
S1=A、S2=D）：**只搬增量规则进现有检查链，全都搬**，不引入 Node 侧车。

## 做什么（只做字面核对和统计）

- `repeated-sentence`：同章内 ≥15 字、句末标点、出现 ≥2 次的完全相同的句子。
- `name-drift`：正文候选与设定集已知名（含 alias.json 别名）形近但未登记
  （姓氏锚点 + 编辑距离 + 说话/频次/跨章五道闸，照搬原型）。
- `character-dropout`：出现过 ≥8 章的角色，最后出现后连续 ≥5 章缺席（全书 ≥10 章才启用）。
- 角色出场矩阵（逐章次数）与 `never_met`（出现过 ≥10 章的主要角色从未同章）。
- 伏笔记录里的**埋点章号存在性**与**埋点原文回验**（只在记录带 `evidence` 时做；
  没有原句就明确标“未回验”，绝不用大纲钩子冒充正文原句）。
- 对比起点：finding 指纹 = 规则 + 文件 + 标题（**不含行号**，行号平移不算新问题）。

**不重复墨坊已有规则**：死亡后再现/年份回退/未知人名在 `utils/story_state.py`；
导出期章号重复在 `utils/export_check.py`；伏笔闲置在 `utils/foreshadow.py`；
关系网在 `RoleGraph.vue`；复读 3 行在 `quality_checklist.py`。

## 纪律

- 只读正文与设定，不生成、不修改正文，**只报不拦**，不调模型。
- 所有判断都带 文件/行/原句；做不了语义矛盾（不做），也不拿统计假装能理解。
- 全部路径经 `root` 参数；不写 `Path("data/...")` 相对路径。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path

_SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from utils.file_io import read_text, write_text                    # noqa: E402

ROOT_DEFAULT = _SCRIPTS_DIR.parent
CHAPTER_LAYERS = ("refined", "checked", "raw")
BASELINE_REL = "data/state/consistency_baseline.json"
BASELINE_HISTORY_REL = "data/state/history"
# 2026-12-23：每章写完后自动复查的最近一次快照（只留摘要+发现，不含矩阵全文）。
SNAPSHOT_REL = "data/state/consistency/latest.json"
SNAPSHOT_HISTORY_REL = "data/state/consistency/history"
FINGERPRINT_SEP = "\x01"

# ------------------------------------------------------------------ 词表（照搬一致性检查器 lexicon.mjs）
SURNAMES = set(
    "赵錢钱孙李周吴郑王冯陈褚卫蒋沈韩杨朱秦尤许何吕施张孔曹严华金魏陶姜戚谢邹喻柏水窦章云苏潘葛奚范彭郎鲁韦昌马苗凤花方俞任袁柳酆鲍史唐费廉岑薛雷贺倪汤滕殷罗毕郝邬安常乐于时傅皮卞齐康伍余元卜顾孟平黄和穆萧尹姚邵湛汪祁毛禹狄米贝明臧计伏成戴谈宋茅庞熊纪舒屈项祝董梁杜阮蓝闵席季麻强贾路娄危江童颜郭梅盛林刁钟徐邱骆高夏蔡田樊胡凌霍虞万支柯昝管卢莫经房裘缪干解应宗丁宣贲邓郁单杭洪包诸左石崔吉钮龚程嵇邢滑裴陆荣翁荀羊於惠甄曲家封芮羿储靳汲邴糜松井段富巫乌焦巴弓牧隗山谷车侯宓蓬全郗班仰秋仲伊宫宁仇栾暴甘钭厉戎祖武符刘景詹束龙叶幸司韶郜黎蓟薄印宿白怀蒲邰从鄂索咸籍赖卓蔺屠蒙池乔阴胥能苍双闻莘党翟谭贡劳逄姬申扶堵冉宰郦雍郤璩桑桂濮牛寿通边扈燕冀郏浦尚农温别庄晏柴瞿阎充慕连茹习宦艾鱼容向古易慎戈廖庾终暨居衡步都耿满弘匡国文寇广禄阙东欧殳沃利蔚越夔隆师巩厍聂晁勾敖融冷訾辛阚那简饶空曾毋沙乜养鞠须丰巢关蒯相查后荆红游竺权逯盖益桓公"
    + "賈鄭陳張劉楊黃趙吳週徐孫馬朱胡郭何高羅梁謝宋唐許韓馮鄧曹彭曾蕭田董袁潘蔣蔡杜葉蘇魏呂丁任沈姚盧姜崔鐘譚陸汪範金廖夏韋白鄒孟熊秦邱江尹薛閻段雷侯龍史陶黎賀顧毛郝龔邵萬錢嚴覃武戴莫孔向湯常溫康施文牛樊葛邢安齊易喬伍龐顏倪莊聶章魯岳翟殷詹申歐耿關蘭焦俞左柳甘祝包寧尚符舒阮柯紀梅童凌畢單季裴霍涂成苗谷盛曲翁冉駱藍路游辛靳管柴蒙鮑華喻祁蒲房滕屈饒解牟艾尤陽時穆農司卓古吉繆簡車項連蘆麥褚婁竇戚岑景黨宮費卜冷晏席衛米柏宗瞿桂全佟應臧閔苟鄔邊卞姬師和仇欒隋商刁沙榮巫寇桑郎甄叢仲虞敖鞏明佘池查麻苑遲官封談匡鞠惠荊樂冀郁胥南班儲原慄燕楚鄢勞諶奚皮粟冼藺樓盤滿聞位厲伊區郜海闞花權強帥屠豆樸蓋練廉禹井祖漆巴豐支卿國狄平計索宣晉相初門雲容敬來扈晁芮都普闕浦戈伏鹿薄邸雍辜羊阿烏母裘修邰赫杭況宿鮮印逯隆茹諸戰慕危玉銀亢嵇哈湛賓戎勾茅利於居揭香"
)
STOP_TAIL = set(
    "的道了着过是在和与把被让给从向对为就都也还又只才很更最不没无有会能可将已正刚曾却便即而且或若如因虽但则之其此那这我你他她它们个些位名只条张件次回遍声句步眼手头脸身心口脚"
    + "说问答笑哭走站坐看听想要来去上下出入起落开合多少大小长短高低远近前后左右里外中间时地"
    + "肩腰膝腿臂腕指发眉唇齿舌颈胸腹足耳鼻眼袖死跪提抱拉推拽扶按捏握抬低转躺卧趴蹲跑跳飞"
    + "盯望瞧瞅叹气喊叫嚷骂念读唱哼咳喘颤抖摇晃挥摆伸缩退进停歇住留离去归回穿脱戴摘拿放"
    + "砸砍刺劈挑拨拂扫擦拭揉搓敲撞踢踩踏跨迈追逃躲藏射投扔抛接递送给借偷抢夺藏埋挖填压顶摸抱亲貼贴拍打抓握"
    + "說問答曰嚷罵嘆喝咐議侍發許銀兩衣裳見聽望瞧忙便就才只一二三四五六七八九十百"
)
FUNCTION_CHARS = re.compile(r"[的了着过是在和与把被让给从向对为也就都还又只才很更最不没无有之其此]")
_SPEAK_STRONG = re.compile(
    r"""([\u4e00-\u9fa5]{2,3})(?:道|說道|说道|說|曰)(?=[：:，,。\u300c“”"'\u3000\s])"""
)
_SPEAK_WEAK = re.compile(
    r"""([\u4e00-\u9fa5]{2,3})(?:说|說|问|問|答)(?=[：:\u300c“"])"""
)
KINSHIP = re.compile(
    r"""([\u4e00-\u9fa5]{2,3})(?:姐姐|妹妹|哥哥|弟弟|姊姊|兄长|姐姐大人|老师|先生|大人|阁下|殿下|酱|醬)"""
)
_BAD_HEAD = set("和与跟对给让被把在是的了着过也都还又只才很更最不没无有这会那我们你他她它自己上下前后里外")
_NON_NAMES = set((
    "什么 怎么 这个 那个 一个 两个 我们 你们 他们 她们 自己 如今 可知 不得 不知 那里 这里 "
    "说道 說道 起来 起來 出来 出來 过来 過來 下来 下來 上去 下去 进去 進去 一时 一時 一面 一样 一樣 "
    "不敢 不能 不是 没有 沒有 只见 只見 只是 就是 还是 還是 但是 于是 於是 所以 因为 因為 "
    "姑娘 奶奶 太太 老爷 老爺 夫人 娘子 姐姐 妹妹 哥哥 兄弟 丫头 丫頭 小厮 媳妇 媳婦 嬤嬤 嬷嬷 "
    "丫鬟 婆子 小子 儿女 大夥 众人 眾人 诸人 諸人 别人 別人 人家 大家 姊妹 東西 小厮 小廝 "
    "如此 这样 這樣 那般 这般 這般 何等 好生 商量 商议 伏侍 越发 越發 许多 許多 银子 銀子 银两 銀兩 "
    "母亲 母親 富贵 富貴 海棠 荣府 榮府 荣国府 榮國府 宁府 寧府 衣裳 早饭 早飯 晚饭 晚飯 "
    "笑道 哭道 怒道 忙道 又道 便道 也道 都道 只道 才道 却道 卻道 因道 遂道 乃道 复道 復道 "
    "也不知 都不 也都 便也 又不 也不 还又 卻又 却又 "
    "谢谢 謝謝 多谢 多謝 感谢 感謝 抱歉 对不起 對不起 麻烦 麻煩 辛苦 拜托 拜託 请问 請問 "
    "喜欢 喜歡 感觉 感覺 相信 或者 既然 所以 但是 因为 因為 如果 虽然 雖然 "
    "抱抱 摸摸 亲亲 親親 贴贴 貼貼 安慰 陪伴 想念 担心 擔心 开心 開心 难过 難過"
).split())

_RULE_LABEL = {
    "repeated-sentence": "重复句",
    "name-drift": "名字变体",
    "character-dropout": "角色断线",
    "foreshadow-ledger": "伏笔记录",
    "foreshadow-evidence": "伏笔原文",
}
_SEVERITY_RANK = {"error": 0, "warn": 1, "info": 2}


def is_plausible_name(cand):
    """候选名是否像个人名（结构层面，不含统计）—— 与原型 lexicon 同一判据。"""
    if not cand or len(cand) < 2:
        return False
    if cand in _NON_NAMES:
        return False
    if cand[0] in _BAD_HEAD:
        return False
    if cand[-1] in STOP_TAIL:
        return False
    if FUNCTION_CHARS.search(cand[1:]):
        return False
    return True


def levenshtein(a, b):
    if a == b:
        return 0
    m, n = len(a), len(b)
    if not m:
        return n
    if not n:
        return m
    prev = list(range(n + 1))
    cur = [0] * (n + 1)
    for i in range(1, m + 1):
        cur[0] = i
        for j in range(1, n + 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1,
                         prev[j - 1] + (0 if a[i - 1] == b[j - 1] else 1))
        prev, cur = cur, prev
    return prev[n]


# ------------------------------------------------------------------ 读取（全部经 root）
def _load_chapters(root):
    """每章取最新层（refined > checked > raw）。返回 (chapters, unreadable)。"""
    root = Path(root)
    by_no = {}
    unreadable = []
    for layer in CHAPTER_LAYERS:
        d = root / "data" / "chapters" / layer
        if not d.is_dir():
            continue
        for p in sorted(d.glob("*.md")):
            try:
                no = int(p.stem)
            except ValueError:
                continue                       # 只认 NN.md；别把 history/notes 读成章
            if no in by_no:
                continue                       # 上层已经拿到这一章
            try:
                text = read_text(p)
            except Exception as e:             # noqa: BLE001
                unreadable.append({"file": "%s/%s" % (layer, p.name),
                                   "error": "%s: %s" % (type(e).__name__, e)})
                continue
            lines = text.splitlines()
            title = _guess_title(lines, no)
            by_no[no] = {
                "no": no, "file": p.name, "layer": layer,
                "lines": lines, "text": "\n".join(lines), "title": title,
            }
    return [by_no[k] for k in sorted(by_no)], unreadable


def _guess_title(lines, no):
    for raw in lines[:30]:
        t = raw.strip()
        if not t:
            continue
        if re.match(r"^#{1,3}\s+", t):
            return re.sub(r"^#{1,3}\s+", "", t).strip()
        if re.match(r"^第.{1,8}章", t):
            return t
        break
    return "第%d章" % no


def _load_characters(root):
    """读设定集角色 + alias.json（{别名: 正式名}）。

    返回 (canonical_names, aliases_by_name, notes)。角色全集只认**设定集**正主：
    未入设定集的名字由“正文专名对账”面板负责（EntityDriftPanel），不在这里再造一套。
    """
    root = Path(root)
    notes = []
    setting = {}
    p = root / "data" / "setting" / "setting.json"
    if p.exists():
        try:
            setting = json.loads(read_text(p))
        except Exception as e:              # noqa: BLE001
            notes.append("设定集读不出来（%s），角色类检查只按别名表跑" % type(e).__name__)
    names = []
    for c in (setting.get("characters") or []) if isinstance(setting, dict) else []:
        if not isinstance(c, dict):
            continue
        n = str((c or {}).get("name") or "").strip()
        if n and n not in names:
            names.append(n)
    aliases_by_name = {n: [] for n in names}
    alias_path = root / "data" / "setting" / "alias.json"
    dangling_aliases = []
    if alias_path.exists():
        try:
            raw = json.loads(read_text(alias_path))
        except Exception as e:              # noqa: BLE001
            raw = {}
            notes.append("别名表读不出来（%s），按无别名处理" % type(e).__name__)
        if isinstance(raw, dict):
            for alias, canon in raw.items():
                a = str(alias or "").strip()
                c = str(canon or "").strip()
                if not a or not c or a == c:
                    continue
                if c in aliases_by_name:
                    if a not in aliases_by_name[c]:
                        aliases_by_name[c].append(a)
                else:
                    dangling_aliases.append("%s→%s" % (a, c))
    if dangling_aliases:
        sample = "、".join(dangling_aliases[:3])
        notes.append("别名表里有 %d 个别名指向设定集里没有的名字，已忽略（例：%s）"
                     % (len(dangling_aliases), sample))
    return names, aliases_by_name, notes


def _normalize_text(s):
    s = re.sub(r"[\s\u3000]+", "", str(s or ""))
    return re.sub(r"[，。、；：！？,.!?;:'\"“”‘’\u300c\u300d\u300e\u300f]", "", s)


# ------------------------------------------------------------------ 规则：同章重复句
def detect_repeated_sentences(chapters, min_len=15):
    findings = []
    end_re = re.compile(r"[。！？!?…\u300d\u300f）)]$")
    han_re = re.compile(r"[\u4e00-\u9fa5]")
    for ch in chapters:
        seen = {}
        for line_no, text in enumerate(ch.get("lines") or [], 1):
            if not text:
                continue
            for raw in re.split(r"(?<=[。！？!?])", text):
                s = re.sub(r"\s+", "", raw.strip())
                if len(s) < min_len:
                    continue
                if not end_re.search(s):
                    continue
                if not han_re.search(s):
                    continue
                seen.setdefault(s, []).append({"line": line_no, "text": raw.strip()})
        for sentence, hits in seen.items():
            if len(hits) < 2:
                continue
            gap = hits[-1]["line"] - hits[0]["line"]
            findings.append({
                "rule": "repeated-sentence", "rule_label": _RULE_LABEL["repeated-sentence"],
                "severity": "warn", "chapter": ch["no"],
                "title": "第 %d 章有 %d 处完全相同的句子" % (ch["no"], len(hits)),
                "message": "“%s%s”出现 %d 次，相隔 %d 行。多半是改稿时旧的没删干净。"
                           % (sentence[:40], "…" if len(sentence) > 40 else "",
                              len(hits), gap),
                "file": ch["file"], "line": hits[0]["line"],
                "snippet": sentence[:80],
                "hint": "若是有意复沓（如咒语、口号），可忽略；否则检查是否重复粘贴。",
            })
    return findings


# ------------------------------------------------------------------ 规则：名字变体（原型 names.mjs）
def _extract_name_candidates(chapters):
    stats = {}
    run_re = re.compile(r"[\u4e00-\u9fa5]{2,4}")
    for ch in chapters:
        for line_no, text in enumerate(ch.get("lines") or [], 1):
            if not text:
                continue
            for m in run_re.finditer(text):
                run = m.group(0)
                for start in range(len(run) - 1):
                    if run[start] not in SURNAMES:
                        continue
                    for ln in (2, 3):
                        if start + ln > len(run):
                            break
                        cand = run[start:start + ln]
                        if cand[0] not in SURNAMES or not is_plausible_name(cand):
                            continue
                        rec = stats.get(cand)
                        if rec is None:
                            rec = {"count": 0, "first": None, "chapters": set()}
                            stats[cand] = rec
                        rec["count"] += 1
                        rec["chapters"].add(ch["no"])
                        if rec["first"] is None:
                            rec["first"] = {
                                "file": ch["file"], "line": line_no,
                                "snippet": text.strip()[:60], "chapter": ch["no"],
                            }
    return stats


def _collect_speaker_names(chapters):
    speak = {}
    for ch in chapters:
        for text in ch.get("lines") or []:
            if not text:
                continue
            for rex in (_SPEAK_STRONG, _SPEAK_WEAK):
                for m in rex.finditer(text):
                    cand = m.group(1)
                    if not is_plausible_name(cand):
                        continue
                    speak[cand] = speak.get(cand, 0) + 1
    return speak


def _count_name_freq(chapters, names):
    counts = {}
    names = [n for n in dict.fromkeys(names) if n]
    for ch in chapters:
        text = ch.get("text") or ""
        for name in names:
            c = text.count(name)
            if c:
                counts[name] = counts.get(name, 0) + c
    return counts


def build_known_names(names, aliases_by_name):
    """正式名 + 别名 → 正式名（原型 buildKnownNames 同形）。"""
    known = {}
    for n in names:
        known[n] = n
        for a in aliases_by_name.get(n, []):
            if a and a not in known:
                known[a] = n
    return known


def detect_name_drift(chapters, known, min_count=3):
    if not known:
        return []
    candidates = _extract_name_candidates(chapters)
    speakers = _collect_speaker_names(chapters)
    known_freq = _count_name_freq(chapters, list(known.keys()))
    buckets = {}
    for name in known:
        buckets.setdefault(name[0], []).append(name)
    findings = []
    for cand, stat in candidates.items():
        if cand in known or stat["count"] < min_count:
            continue
        best = None
        for name in buckets.get(cand[0], []):
            if abs(len(cand) - len(name)) > 1:
                continue
            d = levenshtein(cand, name)
            prefix_hit = cand.startswith(name) and len(cand) == len(name) + 1
            trunc_hit = name.startswith(cand) and len(name) == len(cand) + 1
            kind, score = None, None
            if d == 1 and len(cand) == len(name):
                kind, score = "typo", 1
            elif prefix_hit:
                kind, score = "suffix", 1.5
            elif trunc_hit:
                kind, score = "truncate", 2
            if kind and (best is None or score < best["score"]):
                best = {"name": name, "kind": kind, "score": score}
        if not best:
            continue
        cand_talks = speakers.get(cand, 0)
        if cand_talks < 1:                  # 闸门一：候选必须开口说过话
            continue
        known_talks = speakers.get(best["name"], 0)
        if cand_talks >= 3 and known_talks >= 3:
            continue                         # 闸门三：两者都是活跃说话角色
        known_count = known_freq.get(best["name"], 0)
        if known_count and stat["count"] > 20 and stat["count"] > known_count * 0.08:
            continue                         # 闸门四：频次必须显著低于正主
        if len(stat["chapters"]) < 2:
            continue                         # 闸门五：跨章出现才算真变体
        kind_text = {
            "typo": "与“%s”仅一字之差，疑为笔误" % best["name"],
            "suffix": "是“%s”多一个后缀的变体" % best["name"],
            "truncate": "是“%s”少一个字的缩写/漏字" % best["name"],
        }[best["kind"]]
        first = stat["first"]
        findings.append({
            "rule": "name-drift", "rule_label": _RULE_LABEL["name-drift"],
            "severity": "error" if best["kind"] == "typo" else "warn",
            "chapter": first["chapter"],
            "title": "疑似名字变体：%s" % cand,
            "message": "“%s”出现 %d 次，“%s”出现 %d 次。%s，但设定集未登记。"
                       % (cand, stat["count"], best["name"], known_count, kind_text),
            "file": first["file"], "line": first["line"],
            "snippet": first["snippet"],
            "hint": "若两者本就是两个不同的人，补进设定集即可消除本条。",
        })
    return findings


# ------------------------------------------------------------------ 矩阵 / 断线 / 从未同章
def build_matrix_rows(chapters, names, aliases_by_name):
    chapter_nos = [ch["no"] for ch in chapters]
    rows = []
    for name in names:
        forms = [name] + [a for a in aliases_by_name.get(name, []) if a and a != name]
        per = {}
        for ch in chapters:
            text = ch.get("text") or ""
            c = sum(text.count(f) for f in dict.fromkeys(forms))
            if c:
                per[ch["no"]] = c
        total = sum(per.values())
        appeared = sorted(per.keys())
        cells = [per.get(no, 0) for no in chapter_nos]
        rows.append({
            "name": name, "cells": cells, "total": total,
            "span": len(appeared), "first": appeared[0] if appeared else None,
            "last": appeared[-1] if appeared else None,
            "max": max([1] + cells),
            "per_chapter": {str(k): v for k, v in per.items()},
        })
    rows.sort(key=lambda r: (-r["total"], r["name"]))
    cols = [{"no": ch["no"], "title": ch.get("title") or ("第%d章" % ch["no"])}
            for ch in chapters]
    return cols, rows


def detect_dropouts(rows, chapters, min_span=8, min_gap=5):
    findings = []
    total = len(chapters)
    if total < 10:
        return findings
    idx_by_no = {ch["no"]: i for i, ch in enumerate(chapters)}
    for r in rows:
        span = r.get("span", 0)
        if span < min_span:
            continue
        last_no = r.get("last")
        idx = idx_by_no.get(last_no)
        if idx is None:
            continue
        gap = total - 1 - idx
        if gap < min_gap:
            continue
        last_ch = chapters[idx]
        findings.append({
            "rule": "character-dropout", "rule_label": _RULE_LABEL["character-dropout"],
            "severity": "info", "chapter": last_no,
            "title": "“%s”在第 %d 章之后再未出现" % (r["name"], last_no),
            "message": "它出现过 %d 章、共 %d 次，最后 %d 章彻底缺席（全书 %d 章）。"
                       % (span, r.get("total", 0), gap, total),
            "file": last_ch["file"], "line": 1, "snippet": "",
            "hint": "阶段性角色正常退场可忽略；若是主要角色，检查是否漏写或忘了收线。",
        })
    return findings


def detect_never_met(rows, min_span=10):
    major = [r for r in rows if r.get("span", 0) >= min_span]
    pairs = []
    for i in range(len(major)):
        a = major[i]
        for j in range(i + 1, len(major)):
            b = major[j]
            common = set(a.get("per_chapter") or {}) & set(b.get("per_chapter") or {})
            if not common:
                pairs.append([a["name"], b["name"]])
    return pairs


# ------------------------------------------------------------------ 伏笔记录（只搬不兼容里的“能字面核”那两条）
def _locate_line(chapter, evidence):
    target = _normalize_text(evidence)
    if not target:
        return 0
    for i, text in enumerate(chapter.get("lines") or [], 1):
        if target in _normalize_text(text):
            return i
    probe = target[:6]
    if len(probe) >= 4:
        for i, text in enumerate(chapter.get("lines") or [], 1):
            if probe and probe in _normalize_text(text):
                return i
    return 0


def _foreshadow_checks(root, chapters):
    """伏笔记录：埋点章号存在 + 埋点原文回验（有 evidence 才做）。

    逾期沿用伏笔面板的“闲置 N 章”口径，不在这里重复报。
    """
    root = Path(root)
    findings, notes = [], []
    stats = {
        "total": 0, "with_planted": 0, "no_planted": 0,
        "evidence_checked": 0, "evidence_ok": 0, "evidence_missing": 0,
        "paid": 0, "broken": 0,
    }
    try:
        from utils import foreshadow as fs
        data = fs.collect(
            outline_dir=root / "data" / "outline" / "chapters",
            global_outline=root / "data" / "outline" / "global.md",
            status_path=root / "data" / "state" / "foreshadow_status.json",
            latest_chapter=(max([c["no"] for c in chapters]) if chapters else 0),
        )
    except Exception as e:                  # noqa: BLE001
        notes.append("伏笔记录读不出来（%s: %s）—— 伏笔回验没做，不是通过"
                     % (type(e).__name__, str(e)[:120]))
        return findings, stats, notes
    items = data.get("items") or []
    stats["total"] = len(items)
    notes.extend(data.get("notes") or [])
    by_no = {ch["no"]: ch for ch in chapters}
    for item in items:
        title = str(item.get("text") or item.get("title") or "").strip() or "(无标题)"
        label = ("%s · %s" % (item.get("id"), title[:40])) if item.get("id") else title[:40]
        planted = item.get("planted")
        if planted is None:
            stats["no_planted"] += 1
            continue
        try:
            planted_no = int(planted)
        except (TypeError, ValueError):
            planted_no = None
        ch = by_no.get(planted_no) if planted_no is not None else None
        if ch is None:
            stats["broken"] += 1
            findings.append({
                "rule": "foreshadow-ledger", "rule_label": _RULE_LABEL["foreshadow-ledger"],
                "severity": "error", "chapter": None,
                "title": "伏笔“%s”的埋点章号不存在" % label,
                "message": "记录写第 %s 章，但章节里没有这一章。" % str(planted),
                "file": "foreshadow_status.json", "line": 0,
                "snippet": json.dumps(item, ensure_ascii=False)[:80],
                "hint": "章号是记录与正文之间唯一的锚，错了整条就失效。",
            })
            continue
        stats["with_planted"] += 1
        evidence = item.get("evidence")
        target = _normalize_text(evidence)
        if target:
            stats["evidence_checked"] += 1
            chapter_norm = _normalize_text(ch.get("text"))
            if target in chapter_norm:
                stats["evidence_ok"] += 1
            else:
                elsewhere = [c for c in chapters
                             if c["no"] != ch["no"]
                             and target in _normalize_text(c.get("text"))]
                stats["broken"] += 1
                findings.append({
                    "rule": "foreshadow-evidence", "rule_label": _RULE_LABEL["foreshadow-evidence"],
                    "severity": "error", "chapter": elsewhere[0]["no"] if elsewhere else planted_no,
                    "title": "伏笔“%s”的埋点原文在第 %d 章找不到"
                             % (label, planted_no),
                    "message": ("该原文实际出现在第 %s 章，疑似埋点章号记错。"
                                % "、".join(str(c["no"]) for c in elsewhere))
                               if elsewhere else "全书都找不到这段原文，记录与正文已经脱钩。",
                    "file": elsewhere[0]["file"] if elsewhere else ch["file"],
                    "line": _locate_line(elsewhere[0], evidence) if elsewhere else 0,
                    "snippet": str(evidence)[:60],
                    "hint": "要么改记录，要么改正文；不能两边都放着。",
                })
        else:
            stats["evidence_missing"] += 1
        paid = item.get("paidChapter")
        if paid not in (None, ""):
            try:
                paid_no = int(paid)
            except (TypeError, ValueError):
                paid_no = None
            paid_ch = by_no.get(paid_no) if paid_no is not None else None
            if paid_ch is None:
                stats["broken"] += 1
                findings.append({
                    "rule": "foreshadow-ledger", "rule_label": _RULE_LABEL["foreshadow-ledger"],
                    "severity": "error", "chapter": None,
                    "title": "伏笔“%s”的回收章号不存在" % label,
                    "message": "记录写第 %s 章回收，但章节里没有这一章。" % str(paid),
                    "file": "foreshadow_status.json", "line": 0,
                    "snippet": json.dumps(item, ensure_ascii=False)[:80],
                    "hint": "补正章号，或改为未回收。",
                })
            else:
                stats["paid"] += 1
                if paid_no < planted_no:
                    stats["broken"] += 1
                    findings.append({
                        "rule": "foreshadow-ledger",
                        "rule_label": _RULE_LABEL["foreshadow-ledger"],
                        "severity": "error", "chapter": paid_no,
                        "title": "伏笔“%s”的回收早于埋设" % label,
                        "message": "埋在第 %d 章，却记在第 %d 章回收。" % (planted_no, paid_no),
                        "file": "foreshadow_status.json", "line": 0,
                        "snippet": json.dumps(item, ensure_ascii=False)[:80],
                        "hint": "要么章号写反了，要么这是另一条伏笔。",
                    })
    if stats["evidence_missing"]:
        notes.append("伏笔记录里有 %d 条没有“埋点原句”，未做原文回验 —— 不从章大纲钩子猜原句。"
                     % stats["evidence_missing"])
    if stats["no_planted"]:
        notes.append("伏笔记录里有 %d 条没有埋点章号，未做章号/原文回验。"
                     % stats["no_planted"])
    return findings, stats, notes


# ------------------------------------------------------------------ 对比起点（基线）
def fingerprint(finding):
    return FINGERPRINT_SEP.join([
        str(finding.get("rule") or ""),
        str(finding.get("file") or ""),
        str(finding.get("title") or ""),
    ])


def build_baseline(payload):
    now = datetime.now().isoformat(timespec="seconds")
    return {
        "version": 1,
        "saved_at": now,
        "chapter_count": payload.get("chapter_count", 0),
        "findings": [{
            "key": fingerprint(f), "rule": f.get("rule"), "rule_label": f.get("rule_label"),
            "severity": f.get("severity"), "title": f.get("title"),
            "file": f.get("file"), "line": f.get("line"), "chapter": f.get("chapter"),
            "message": f.get("message"), "snippet": f.get("snippet"),
            "hint": f.get("hint"),
        } for f in (payload.get("findings") or [])],
    }


def baseline_path(root):
    return Path(root) / BASELINE_REL


def load_baseline(root):
    p = baseline_path(root)
    if not p.exists():
        return None
    try:
        data = json.loads(read_text(p))
        if not isinstance(data, dict) or not isinstance(data.get("findings"), list):
            return None
        return data
    except Exception:                       # noqa: BLE001
        return None


def diff_baseline(baseline, findings):
    old_keys = {f.get("key") for f in (baseline.get("findings") or [])}
    new_keys = {fingerprint(f) for f in findings}
    added = [f for f in findings if fingerprint(f) not in old_keys]
    fixed = [f for f in (baseline.get("findings") or []) if f.get("key") not in new_keys]
    return {
        "baseline_at": baseline.get("saved_at") or "",
        "baseline_chapters": baseline.get("chapter_count") or 0,
        "added": added,
        "fixed": fixed,
        "unchanged": len(findings) - len(added),
    }


def save_baseline(root, payload=None):
    root = Path(root)
    if payload is None:
        payload = run(root)
    baseline = build_baseline(payload)
    p = baseline_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    if p.exists():
        try:
            hist_dir = root / BASELINE_HISTORY_REL
            hist_dir.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            write_text(hist_dir / ("consistency_baseline_%s.json" % stamp),
                       read_text(p))
        except Exception:                   # noqa: BLE001
            pass                            # 备份失败不挡本次保存；旧文件仍在
    write_text(p, json.dumps(baseline, ensure_ascii=False, indent=2))
    return baseline


# ------------------------------------------------------------------ 自动复查快照（每章写完后）
def snapshot_path(root):
    return Path(root) / SNAPSHOT_REL


def build_snapshot(payload, trigger="manual", chapter=None):
    """把一次检查压成可落盘的快照：摘要 + 发现 + 说明，不存出场矩阵全文。"""
    return {
        "version": 1,
        "saved_at": datetime.now().isoformat(timespec="seconds"),
        "trigger": str(trigger or "manual"),
        "chapter": chapter,
        "chapter_count": payload.get("chapter_count", 0),
        "summary": payload.get("summary") or {},
        "findings": payload.get("findings") or [],
        "notes": payload.get("notes") or [],
    }


def save_snapshot(root, payload=None, *, trigger="manual", chapter=None):
    """保存最近一次复查快照；旧快照先备份进 consistency/history/。

    失败只抛给调用方决定（stage4 会吞掉并打印，不影响本章成稿）。
    """
    root = Path(root)
    if payload is None:
        payload = run(root)
    snap = build_snapshot(payload, trigger=trigger, chapter=chapter)
    p = snapshot_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    if p.exists():
        try:
            hist_dir = root / SNAPSHOT_HISTORY_REL
            hist_dir.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            write_text(hist_dir / ("consistency_latest_%s.json" % stamp), read_text(p))
        except Exception:                   # noqa: BLE001
            pass
    write_text(p, json.dumps(snap, ensure_ascii=False, indent=2))
    return snap


def load_snapshot(root):
    p = snapshot_path(root)
    if not p.exists():
        return None
    try:
        data = json.loads(read_text(p))
        if not isinstance(data, dict):
            return None
        if not isinstance(data.get("summary"), dict):
            return None
        return data
    except Exception:                       # noqa: BLE001
        return None


# ------------------------------------------------------------------ 总入口
def run(root):
    """对 root 这本书跑全部检查。只读，零 token；返回 JSON 友好 dict。"""
    root = Path(root)
    chapters, unreadable = _load_chapters(root)
    names, aliases_by_name, lore_notes = _load_characters(root)
    known = build_known_names(names, aliases_by_name)
    notes = list(lore_notes)

    findings = []
    findings.extend(detect_repeated_sentences(chapters))
    findings.extend(detect_name_drift(chapters, known))
    cols, rows = build_matrix_rows(chapters, names, aliases_by_name)
    findings.extend(detect_dropouts(rows, chapters))
    never_met = detect_never_met(rows)
    fs_findings, fs_stats, fs_notes = _foreshadow_checks(root, chapters)
    findings.extend(fs_findings)
    notes.extend(fs_notes)

    if not chapters:
        notes.insert(0, "还没有章节正文 —— 没有可检查的内容；读不到不等于通过。")
    if chapters and not names:
        notes.append("设定集里没有角色：名字变体、出场分布和角色断线都无法检查；先补设定集角色。")
    if chapters and len(chapters) < 10:
        notes.append("全书不足 10 章：角色断线检查不启用（原规则门槛）。")
    for u in unreadable:
        notes.append("有一篇章节读不出来（%s）：%s —— 该章没有参与检查" % (u["file"], u["error"]))

    findings.sort(key=lambda f: (
        _SEVERITY_RANK.get(f.get("severity"), 9),
        f.get("chapter") if isinstance(f.get("chapter"), int) else 0,
        f.get("file") or "", f.get("line") or 0, f.get("title") or "",
    ))
    summary = {
        "total": len(findings),
        "error": sum(1 for f in findings if f.get("severity") == "error"),
        "warn": sum(1 for f in findings if f.get("severity") == "warn"),
        "info": sum(1 for f in findings if f.get("severity") == "info"),
    }
    payload = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "chapter_count": len(chapters),
        "chapters": [{"no": ch["no"], "file": ch["file"], "layer": ch["layer"],
                      "title": ch.get("title")} for ch in chapters],
        "lore": {"character_count": len(names),
                 "known_name_count": len(known),
                 "alias_count": sum(len(v) for v in aliases_by_name.values())},
        "findings": findings,
        "summary": summary,
        "matrix": {"cols": cols, "rows": rows},
        "never_met": never_met,
        "foreshadow": {"stats": fs_stats},
        "notes": notes,
    }
    baseline = load_baseline(root)
    payload["baseline_diff"] = (diff_baseline(baseline, findings) if baseline else None)
    return payload


def main(argv=None):
    ap = argparse.ArgumentParser(description="一致性检查（只读、不调模型）")
    ap.add_argument("--root", default=str(ROOT_DEFAULT))
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    ap.add_argument("--save-baseline", action="store_true", help="把这次结果存为对比起点")
    ap.add_argument("--fail-on", choices=("error", "warn", "never"), default="never")
    args = ap.parse_args(argv)
    root = Path(args.root).resolve()
    payload = run(root)
    if args.save_baseline:
        payload = run(root)
        baseline = save_baseline(root, payload)
        payload["baseline_diff"] = diff_baseline(baseline, payload["findings"])
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        s = payload["summary"]
        print("[consistency] %d 章 · %d 角色 · %d 错误 / %d 警告 / %d 提示"
              % (payload["chapter_count"], payload["lore"]["character_count"],
                 s["error"], s["warn"], s["info"]))
        for n in payload["notes"]:
            print("  note:", n)
        for f in payload["findings"]:
            print("  [%s] %s · %s:%s — %s"
                  % (f["severity"], f.get("rule_label") or f["rule"],
                     f.get("file") or "-", f.get("line") or 0, f["title"]))
    if args.fail_on == "warn":
        return 1 if payload["summary"]["error"] or payload["summary"]["warn"] else 0
    if args.fail_on == "error":
        return 1 if payload["summary"]["error"] else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
