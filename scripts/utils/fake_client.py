# -*- coding: utf-8 -*-
"""FakeClient：无 LLM 的全链路假执行器（P0-3 先例复活，P0 API 验收专用）。

按任务文件名推断阶段，写出能通过各阶段确定性校验的产物：
- stage1_scraps → data/setting/scraps_merge.json（points/conflicts/open_questions）
- stage1 → data/setting/setting.json（四顶层键 + 至少一个角色）
- stage2/stage2_refine → data/outline/global.md（起承转合/关键节点/预计章节数）
- stage3 → data/outline/chapters/NN.md（核心事件/涉及角色/功能）
- stage4 → data/chapters/raw/NN.md（标题+正文达标字数+quality+summary 注释）
- stage5 → data/chapters/checked/（raw 全量复制）
- stage6 → data/chapters/refined/（checked 复制，字数不变）
- batch_refine → 就地改写目标章节（保留字数，quality 置 8/10），供 auto_rewrite 链路测试
- chapter_review → data/outline/review_report.json（偶数章各 1 条发现）+ 回放 FILE 协议块
- stage5_proofread → 回放裸 JSON 到 stdout（每章 1 条 warn；proofread.py 从 stdout 解析）
- 其余（book_summary 等）→ 任务文本里“写入”目标写一行占位

仅用于 NF_API_ALLOW_FAKE=1 的测试模式与离线集成测试，不进真实流水线。
"""
import json
import os
import re
import time
from pathlib import Path

from utils.file_io import read_text, write_text
from utils.word_count import count_cn_words

NUM = "[0-9]+"
NUM2 = "[0-9]{2}"   # 任务文件名里的两位章号（stage4_ch01.md）


# 静态句库（94 句 / 2294 字）：**逐句独立撰写**，彼此不共享 12 字连续片段。
#
# 为什么必须是静态字面量而非模板拼装：
# 退化检测用“12-gram 重复率”判复读。模板拼装（如 12 主语 x 12 动作 x ...）
# 会让每个片段在一章里出现几十次 —— 即使组合本身不重复，字符级 12-gram
# 仍大量撞车（实测 60%~70%），正文会被判退化。要压到阈值以下，
# 句子之间就不能复用任何 12 字以上的连续片段。实测本句库重复率 0.0000。
_BODY_CORPUS = [
    "他推门进来的时候，屋檐上的水线正连成了串，地上积了一小滩暗色的水。",
    "她停下脚步，侧过脸朝窗外的天色看了一眼，随即收回视线。",
    "老者抬起头，浑浊的眼睛在灯下眯了眯，手指在桌沿上慢慢摩挲。",
    "少年侧过身让出半步路，肩上的包袱却没卸下来，像是随时要走。",
    "那人把杯子放下，杯底和木桌碰出很轻的一响，茶水晃了一圈。",
    "店主擦了擦手，从柜台底下摸出一本卷了边的册子，翻到折角那页。",
    "守卫握紧长枪，枪尖在门框上投下一道细长的影子，随灯苗轻轻晃。",
    "来客抖落肩上的雨珠，进门时鞋底在门槛上蹭了两下才迈进来。",
    "旅人解开斗篷的系带，露出里面浅褐色的衣襟和一柄短刀。",
    "伙计压低声音说了句什么，被外头的雨声盖住，听不真切。",
    "孩子拽住母亲的衣角，仰着脸问了一句，声音里带着困意。",
    "女人拢了拢鬓边散下来的碎发，把包袱往怀里又抱紧了些。",
    "桌上那盏灯的火苗跳了一下，屋里的影子跟着长长短短地变形。",
    "窗外传来车轮碾过石板的声响，由远及近，又慢慢淡下去。",
    "远处钟楼正好敲了七下，余音散在潮湿的空气里，久久不散。",
    "走廊尽头的门开了一道缝，透出昏黄的光，很快又合上了。",
    "鼻尖闻到空气里混着旧纸、潮气和一点烧过柴火的焦味。",
    "指尖在桌面上敲了三下，停顿片刻，又轻轻敲了两下。",
    "呼吸放缓下来，肩膀却仍绷着，像是下定了某个决心。",
    "视线扫过屋里每一个角落，最后落在靠窗那张空着的椅子上。",
    "他把信纸对折两次，收进贴身的袖袋，按了按封口处。",
    "她从怀里摸出一枚旧铜钱，边缘已经被磨得看不出字迹。",
    "地图在膝上缓缓展开，边角有两处折痕，颜色比别处深。",
    "册子上密密麻麻记着些数字，最后一行被划掉了，墨迹很重。",
    "茶早已凉透，杯壁上凝着一圈深褐色的渍，映着灯的火。",
    "炉子里只剩一层暗红的光，柴禾偶尔爆出一个极小的火星。",
    "两个人的影子投在发黄的墙面上，一个高些，一个瘦些。",
    "檐下的水珠一滴一滴往下落，节奏不急，像是数着什么。",
    "夜色从窗棂之间一寸一寸漫进来，把桌角染成半明半暗。",
    "云压得很低，远处山脊的轮廓被雾气糊成了一片灰。",
    "他把地图卷起来，用一根麻绳捆好，塞回背上的行囊。",
    "她伸手拨了拨灯芯，火苗立时亮了些，屋里清楚了几分。",
    "门外传来轻轻的叩门声，三下，停顿，又是三下。",
    "屋里的空气静了片刻，只有雨水顺着屋檐往下淌的声响。",
    "谁也没有先开口，各自看着面前的茶盏，像是在等对方。",
    "他终究还是把杯子端起来，抿了一小口，又放回原处。",
    "她摇了摇头，起身走到窗边，把半开的窗扇往外推了推。",
    "影子在桌上拉长又缩短，随着灯火的晃动来回摇摆。",
    "墙角立着一只旧木箱，铜锁上积了灰，边角磕掉了一小块。",
    "他蹲下身，把箱盖掀开一条缝，往里看了一眼，又合上。",
    "楼梯传来脚步声，停在了门外，几息之后又慢慢走远了。",
    "她把斗篷重新系好，走到门口时回头看了一眼那张桌子。",
    "雨水顺着伞骨汇成细流，滴滴答答落在他脚边的青石上。",
    "店里只剩下最后一位客人，趴在角落的桌上睡着了。",
    "他数了数桌面上的铜板，勉强够再添一壶粗茶。",
    "伙计把门板一块一块装上，最后一块留了道缝没有合严。",
    "远处传来更夫的梆子声，两长一短，说明已经过了子时。",
    "她将灯端起来，光晕随之移动，照见墙上挂着的一幅旧画。",
    "画上是一片模糊的山水，落款处被人用墨涂掉了。",
    "他用指尖碰了碰画框，指尖沾上一层薄薄的灰。",
    "院里的老槐树被风吹得簌簌作响，落了几片叶子在石阶上。",
    "她弯腰拾起其中一片，对着灯看了看叶脉，又轻轻放开。",
    "叶片打着旋落在水洼里，很快就被泡软、沉了下去。",
    "他忽然记起某件旧事，眉头皱起，随即又舒展开来。",
    "她把灯搁回桌面，光晕重新稳住在桌子的正中央。",
    "门外雨势小了些，成了绵密的细丝，斜斜地飘着。",
    "巷子尽头的灯笼在风里晃，红光被雨水晕开成一片。",
    "他站起身，把椅子推回桌下，动作很轻，几乎没有声响。",
    "她跟着站起来，拢了拢衣襟，把包袱重新挎到肩上。",
    "两人一前一后走出店门，脚步踩在湿漉漉的石板上。",
    "身后的门被人从里面合上，屋里的光被截断在门缝处。",
    "雨后的街面泛着微光，倒映着两侧店铺残存的灯火。",
    "他们沿着巷子往北走，两边的屋檐滴着水，敲打伞面。",
    "转过一个弯，前面出现一座石桥，桥头蹲着两只石兽。",
    "桥下的水涨了些，浮着些枯枝和碎叶，缓缓流过去。",
    "他停在桥中央，扶着石栏往下看了一会儿，没有说话。",
    "她也停下来，站在他侧后方半步的位置，安静地等着。",
    "对岸有几户人家还亮着灯，窗纸透出暖黄的一小片。",
    "更远处是一道城墙的轮廓，在夜色里显得格外厚实。",
    "他收回视线，把伞往她那边偏了偏，继续往前走。",
    "城门口的值夜兵卒裹着蓑衣，靠墙站着打盹。",
    "他们从兵卒面前经过，对方掀起眼皮看了一眼，没有拦。",
    "城内主街上的铺子都上了板，只有一家茶棚还亮着。",
    "茶棚里坐着三三两两的人，说话的声压得很低。",
    "他们找了个靠里的位子坐下，要了两碗热汤。",
    "汤面上浮着几点油花，热气扑在脸上，驱散了些寒意。",
    "隔壁桌的人在低声议论什么，提到一个地名和一个姓氏。",
    "她端着碗的手顿了一下，随即若无其事地继续喝汤。",
    "他装作没听见，用筷子拨了拨碗里的葱花。",
    "过了一会儿，隔壁桌的人起身走了，留下几枚铜板在桌上。",
    "棚主过来收拾碗筷，顺手把桌上的铜板收进围裙口袋。",
    "雨已经停了，云层裂开一道缝，露出一点惨白的天光。",
    "他把最后一口汤喝完，放下碗，长长地呼出一口气。",
    "她掏出帕子擦了擦嘴角，把帕子叠好收回袖中。",
    "两人起身离座，帘子被掀开时带进一股清冷的风。",
    "外面的石板上积着浅浅的水，映出他们并行的影子。",
    "远处传来第一声鸡鸣，天边那线白正在慢慢扩大。",
    "他放慢了脚步，她也跟着慢下来，谁都没有提去哪。",
    "巷子转角处立着一根木桩，上面钉着一块褪色的告示。",
    "他走近看了两眼，告示上的字迹已经被雨水泡得模糊。",
    "她站在他身后，借着微光辨认了一会儿，摇了摇头。",
    "两人继续往前，脚步声在空落的街巷里传得很远。",
    "天光渐亮，屋檐的轮廓一点点从灰蓝里浮出来。",
    "一夜就这么过去了，什么都没发生，又像是什么都变了。",
]


_CN_DIGITS = "零一二三四五六七八九"


def _cn_number(n):
    """整数逐位转汉字（如 137 → 一三七）。

    为什么不用阿拉伯数字（2026-11-05）：字数口径改为只计汉字后，打散句的
    唯一性必须由**汉字**提供。阿拉伯数字每位只占 1 字符且被字数口径排除在外，
    章长到 12000 字时模板 12-gram 重复率爬到 35%（撞退化门）；换成汉字数字
    并把槽位加长到 4 个，重复率降到 0.13~0.19（400~12000 实测）。
    """
    return "".join(_CN_DIGITS[int(c)] for c in str(n))


def _distinct_filler(k):
    """逐句唯一的打散句（四个递增序号，全部汉字数字）。

    为什么要它：12-gram 重复率是按**滑动窗口**算的。短句库里每句 <12 字时，
    窗口会跨句取字，只要相邻句序稳定，窗口就会整段复现 → 循环复用句库必然
    推高重复率。把四个递增序号塞进同一句、且让每个 12 字窗口都至少含一个序号，
    复用就不可能形成相同窗口。
    """
    a = _cn_number(k * 137 + 11)
    b = _cn_number(k * 977 + 3)
    c = _cn_number(k * 31 + 7)
    d = _cn_number(k * 1319 + 5)
    return (f"他第{a}次推开那扇旧门，数着第{b}颗星，又把第{c}块砖挪回原位，"
            f"像是把第{d}天的日子重新码了一遍。")


def _words_para(min_words, skip_words=0):
    """生成达标字数、**结构健康**的中文正文（多段、低重复）。

    历史坑（2026-09-20 修）：旧实现是 `sentence * N` —— 同一句重复、
    且**整章一坨无换行**。旧判据只管字数，所以一直放行；补上退化检测后
    立刻被抓（复读率 97% + 单段占 98%），连带打红 `test_failure_paths` F5。

    第二个坑（2026-10-02 修）：本函数按任务里的**字数下限**生成，而句库总量约
    1147 字 → 一旦配置把下限抬过 ~2294 字，句库开始循环复用，12-gram 重复率
    直接飙到 58%（实测 8000 字），撞“复读 >35%”退化门 →
    **一批用 FakeClient 的端到端用例整片假红**（看起来像产品坏了，其实是夹具
    模拟不出长章）。假红比没有测试更糟，所以这里不再依赖"下限不会太大"。

    现策略：**够用就用句库**（保真、不影响既有用例）；**超出容量就整段改用
    逐句唯一的打散句**，任意长度下重复率都压在阈值内。

    ⚠️ 已验证的有效区间（2026-11-05 复核，**汉字口径**）：**400–30000 字均无退化项**
    （12-gram 重复率 0.13~0.21，上限 0.35），覆盖 `chapter.target_words` 的合法边界。
    需要更大规模时把 `_distinct_filler` 的槽位长度调大即可。

    第三个坑（2026-11-05 修）：字数口径改为**只计汉字**后，本函数还按 `len()`
    计字符 —— 标点被算进目标，4000 字的下限实际只生成 3013 个汉字，stage4
    判“字数不在 [4000, 7200] 区间”→ 一批 stage4 端到端用例整片假红。
    **夹具必须与产品同口径**（`utils.word_count.count_cn_words`）。
    """
    corpus = _BODY_CORPUS
    need = max(int(min_words), 400)
    cap = sum(count_cn_words(s) for s in corpus)
    out, total, i = [], 0, 0
    # skip_words：段群任务的正文必须**彼此不同**，否则拼装后整章是同一段话重复 N 次
    # → 撞“复读 12-gram 48%”退化门，加强模式永远过不了（2026-11-17 实测）。
    # 让第 k 群从句库的 (k-1)×配额 处开始取，各群天然不重叠。
    skip = max(0, int(skip_words))
    while skip > 0 and i < len(corpus):
        skip -= count_cn_words(corpus[i])
        i += 1
    if need <= cap:
        while total < need:
            s = corpus[i % len(corpus)]
            out.append(s)
            total += count_cn_words(s)
            i += 1
    else:
        while total < need:
            s = _distinct_filler(i)
            out.append(s)
            total += count_cn_words(s)
            i += 1
    # 每 2 句成一段：产生真实段落结构（段数 >= MIN_PARAGRAPHS）
    paras = ["".join(out[j:j + 2]) for j in range(0, len(out), 2)]
    return "\n\n".join(paras)

def _write_scraps_merge(text):
    """阶段1a：碎片提炼产物（points/conflicts/open_questions）。"""
    m = re.search("写入文件:\\s*([^ \\r\\n]+[.]json)", text)
    p = Path(m.group(1)) if m else Path("data/setting/scraps_merge.json")
    p.parent.mkdir(parents=True, exist_ok=True)
    write_text(p, json.dumps({
        "points": [{
            "id": "p001", "cluster": "fake簇", "cluster_note": "",
            "ts": None, "ts_source": "mtime",
            "content": "（fake）碎片提炼出的一个信息点",
            "suggest_card": "角色卡", "confidence": "low",
            "source_file": "fake.md",
        }],
        "conflicts": [],
        "open_questions": ["（fake）留待作者确定的事项"],
    }, ensure_ascii=False, indent=2))
    return [p]


def _write_setting(_text):
    p = Path("data/setting/setting.json")
    p.parent.mkdir(parents=True, exist_ok=True)
    write_text(p, (
        '{"characters":[{"id":"c1","name":"测试角色","role":"主角",'
        '"traits":["冷静"],"relations":[],"source":"fake"}],'
        '"world":{"locations":[],"factions":[],"magic_system":[],"items":[]},'
        '"plot_fragments":[],"timeline":[],'
        '"_meta":{"version":1,"generated_from":["fake"],"vault_readonly":true}}'))
    return [p]


def _write_global(text):
    # 优先遵循任务里的“写入文件: xxx.md”（与 _write_chapter 一致），
    # 否则退回默认 data/outline/global.md —— 多方案 draft 生成依赖此约定。
    m = re.search("写入文件:\\s*([^ \\r\\n]+[.]md)", text)
    p = Path(m.group(1)) if m else Path("data/outline/global.md")
    p.parent.mkdir(parents=True, exist_ok=True)
    write_text(p, (
        "# 测试书 整体大纲\n\n"
        "## 起\n开篇：主角登场，核心冲突埋设。\n\n"
        "## 承\n发展：矛盾升级，线索铺开。\n\n"
        "## 转\n转折：关键事件爆发。\n\n"
        "## 合\n收束：主线闭合，余韵留白。\n\n"
        "## 关键节点\n- 节点1：起承转合各占一拍\n\n"
        "## 预计章节数\n\n3\n"))
    return [p]


def _write_chapter_outlines(text):
    nums = re.findall("第(" + NUM + ")章", text)
    out = []
    for n in sorted({int(x) for x in nums}):
        p = Path("data/outline/chapters") / (("%02d" % n) + ".md")
        p.parent.mkdir(parents=True, exist_ok=True)
        # 六字段（2026-10-20）：stage3 对**新生成**的章大纲按 strict 校验，
        # 夹具少一个字段整条 stage3 就会红 —— 所以这里必须按生产契约写全。
        write_text(p, ("# 第" + str(n) + "章 大纲（fake）\n\n"
                       "- 核心事件：测试主角想拿到第 " + str(n) + " 份记录，被守门人挡下，最终换了个法子进去\n"
                       "- 涉及角色：测试角色（主角）\n"
                       "- 小目标：拿到第 " + str(n) + " 份旧记录\n"
                       "- 悬念钩子：那份记录上多出一个不认识的名字\n"
                       "- 功能：承接上章，推进主线\n"
                       "- 衔接：接上章结尾的雨夜\n"))
        out.append(p)
    return out


def _shorten_to(text, target):
    """把假正文削到 target 汉字附近，且**保持结构健康**（≥6 段、单段不超一半）。

    为什么需要：`_words_para` 有 400 字硬下限（句库按句累加，短于 400 生成不出来），
    而“严重偏短”的夹具要求正文**低于下限的 60%**（600 下限 → 需要 < 360 汉字）。
    只靠缩放 min_w 撞不到那条分支：请求 180 字也会拿到 ≥400 字。

    为什么按**句**切而不再删整段：只删整段会撞“退化：段落过少（<6 段）”，
    于是打回路径变成“整章重生成”——那是另一条支线，夹具自己就走错路了。
    一句一段：字数压下去，段数反而更多。
    """
    sents = [s.strip() for s in re.split(r"(?<=[。！？])", text) if s.strip()]
    out, total = [], 0
    for s in sents:
        out.append(s)
        total += count_cn_words(s)
        if total >= target and len(out) >= 6:
            break
    return "\n\n".join(out)


def _write_chapter(text, name):
    # 写入/写回都认：扩写任务（`stage4_chNN_expand.md`）的措辞是“写回文件: <原稿路径>”，
    # 只认“写入文件:”会让扩写产物落到 `raw/stage4_chNN_expand.md` 这种野路径上 ——
    # 正文不变（扩写等于没发生），而用例看到的是“扩写跑了却没生效”（2026-11-17 实测）。
    # ⚠️ 这里**不要**写成 raw string：`[^ \\n]` 在 raw 里是"非空格/非反斜杠/非 n"，
    # 而任务里的路径是 Windows 绝对路径（盘符开头、反斜杠分段）→ 一个都匹配不上，
    # 产物会落到 `raw/stage4_chNN.md` 野路径，stage4 判"章节文件未生成"（2026-11-17 实测）。
    m = (re.search("写[入回]文件[:：]\\s*([^ \\n]+[.]md)", text)
         or re.search("写入文件: ([^ \\n]+[.]md)", text))
    out_path = Path(m.group(1)) if m else Path("data/chapters/raw") / name
    # 任务里的字数区间：2026-11-06 起模板写成“正文 **4000-7200 个汉字**”
    # （只计汉字口径），旧写法“字数 4000-7200 字”也认 —— 夹具不许因措辞变化而假红。
    # 第三种（扩写任务，2026-11-17）：句面是“使正文汉字数达到 **630 个左右**
    # （合格区间 600~1200）”—— 只认前两种的话会退回 300 字，扩写等于**没扩**
    # （字数不变 → 又被判短），用例看到的是“扩写跑了却没生效”。
    mm = (re.search(r"(\d+)-(\d+)\s*个?汉字", text)
          or re.search("字数 (" + NUM + ")-(" + NUM + ") 字", text)
          or re.search("合格区间\\s*(" + NUM + ")\\s*[~～-]\\s*(" + NUM + ")", text)
          or re.search("达到\\s*\\**(" + NUM + ")\\s*个?\\s*左右", text))
    min_w = int(mm.group(1)) if mm else 300
    # 测试用“偏短稿”注入（`NF_FAKE_SHORT_RATIO=0.3` → 正文只到下限的 30%）。
    # 为什么要有：验收“严重偏短的章会不会被整章重生成空转掉”必须能让假引擎写出短稿；
    # 假引擎默认永远写满下限，那条路径在夹具里根本走不到。
    # 只作用于**整章首轮**任务（`stage4_chNN.md`）：段群任务（`_gN`）与扩写任务（`_expand`）
    # 照常写满 —— 否则“加强模式/扩写把它们救回来”这个被测前提自己就断了。
    short_target = None
    _ratio = os.environ.get("NF_FAKE_SHORT_RATIO")
    if _ratio and re.fullmatch(r"stage4_ch\d+\.md", name):
        try:
            _r = float(_ratio)
            if _r > 0:
                short_target = max(120, int(min_w * _r))
        except ValueError:
            pass
    chap = ""
    nm = re.search("第(" + NUM + ") 章", name) or re.search("ch(" + NUM2 + ")", name)
    chap = nm.group(1) if nm else "00"
    p = out_path
    p.parent.mkdir(parents=True, exist_ok=True)
    # 段群任务（`stage4_chNN_gK.md`）：每群从本章配额的第 (K-1) 段处取正文，
    # 否则各群产出同一段话，拼装后撞"复读"退化门（加强模式永远过不了）。
    gm = re.search(r"_g(\d+)\.md$", name)
    skip = (int(gm.group(1)) - 1) * min_w if gm else 0
    if short_target:
        body = _shorten_to(_words_para(min_w), short_target)
    elif skip:
        # 只有**段群且非首群**才传 skip_words：别的调用方（用例里的 monkeypatch
        # 包装、老夹具）都按 `_words_para(n)` 单参数签名，多传一个 kwarg 会直接 TypeError
        body = _words_para(min_w, skip_words=skip)
    else:
        body = _words_para(min_w)
    write_text(p, ("## 第" + str(int(chap)) + "章 测试章节\n\n"
                   + body + "\n\n"
                   "<!-- quality: 8/10 -->\n"
                   "<!-- summary: 测试摘要：主角推进主线，无新增设定。 -->\n"))
    return [p]


def _refine_chapter(text):
    """batch_refine / auto_rewrite：按任务里的目标路径就地改写章节。

    fake 语义：保留章节正文与字数（满足 ±20% 铁律），仅把 quality 注释置为 8/10，
    使“重写 → 复评 → 幂等”链路可端到端验证。
    """
    m = re.search("写入[:：]\\s*([^ \\n]+[.]md)", text)
    if not m:
        m = re.search("写入文件[:：]\\s*([^ \\n]+[.]md)", text)
    if not m:
        return _write_generic(text)
    p = Path(m.group(1))
    if not p.exists():
        return _write_generic(text)
    body = read_text(p)
    new_body, n = re.subn(r"<!--\s*quality:\s*[\d.]+(?:\s*/\s*10)?\s*-->",
                          "<!-- quality: 8/10 -->", body)
    if n == 0:
        new_body = body.rstrip() + "\n\n<!-- quality: 8/10 -->\n"
    write_text(p, new_body)
    return [p]


def _write_review_report(text):
    """chapter_review：产出可被 chapter_review.py 解析的审查报告 JSON。

    fake 语义：偶数章各 1 条 warn 发现、奇数章无问题（覆盖"有问题/无问题"两条 GUI 分支），
    报告路径优先取任务里的“写入: xxx.json”，否则回退 data/outline/review_report.json。
    返回 (落盘路径列表, 供 stdout_tail 回放的 FILE 协议文本)——chapter_review 从
    stdout 解析 JSON，故必须回放协议块，只落盘不返回会导致解析失败。
    """
    m = re.search("写入[:：]\\s*([^\\r\\n]+?[.]json)", text)
    p = Path(m.group(1).strip()) if m else Path("data/outline/review_report.json")
    chapters = []
    for d in ("data/chapters/refined", "data/chapters/checked", "data/chapters/raw"):
        dd = Path(d)
        if not dd.is_dir():
            continue
        for f in sorted(dd.glob("*.md")):
            try:
                n = int(f.stem)
            except ValueError:
                continue
            if any(c["n"] == n for c in chapters):
                continue
            findings = []
            if n % 2 == 0:
                findings = [{
                    "id": "f001",
                    "type": "outline_gap",
                    "severity": "warn",
                    "detail": "（fake）第 %d 章疑似遗漏本章大纲的关键事件" % n,
                    "suggested_action": "补写关键事件，保持与大纲一致",
                }]
            chapters.append({"n": n, "findings": findings})
        if chapters:
            break
    chapters.sort(key=lambda c: c["n"])
    payload = json.dumps({"chapters": chapters, "note": "（fake）测试用审查报告"},
                         ensure_ascii=False, indent=2)
    p.parent.mkdir(parents=True, exist_ok=True)
    write_text(p, payload)
    return [p], "===FILE: " + str(p) + "===" + chr(10) + payload + chr(10) + "===END==="


def _write_proofread_findings(text):
    """stage5_proofread：产出可被 proofread.py 解析的 LLM 校对 JSON。

    fake 语义：从任务里数出出现的章号，每章给 1 条 warn（覆盖"有发现"分支），
    并回放裸 JSON 到 stdout（proofread 从 stdout 解析，不读文件）。
    """
    nos = sorted({int(x) for x in re.findall(r"### 第\s*(\d+)\s*章", text)})
    if not nos:
        nos = [1]
    findings = [{
        "chapter": n,
        "type": "fact",
        "severity": "warn",
        "detail": "（fake）第 %d 章存在与设定集不符的称谓用法" % n,
        "location": "（fake）原文片段",
        "suggestion": "（fake）统一为该角色的正式名",
    } for n in nos]
    payload = json.dumps({"findings": findings}, ensure_ascii=False, indent=2)
    return [], payload


def _sq(s):
    return re.sub(r"[\s，。！？；：、“”‘’\u300c\u300d\u300e\u300f\"'（）()…—·,.!?;:]+", "", s or "")


def _fake_quotes(body, n=1):
    """从正文里取 n 句**互不相同**的真实原句（不编造，也不复用）。

    为什么不复用：审美五问有“一问一句”判据，同一句给两问作废。夹具如果用一句糊五问，
    这条判据在生产里就永远没被走到 —— 假绿。
    """
    out = []
    for line in (body or "").splitlines():
        s = line.strip()
        if len(_sq(s)) >= 10 and s not in out:
            out.append(s[:60])
        if len(out) >= n:
            return out
    # 段落不够就按句切（正文可能只有两三段）
    for seg in re.split(r"(?<=[。！？])", body or ""):
        s = seg.strip()
        if len(_sq(s)) >= 10 and s not in out:
            out.append(s[:60])
        if len(out) >= n:
            break
    return out or [(body or "").strip()[:60]]


def _fake_quote(body):
    """兼容旧调用点：取第一句。"""
    return _fake_quotes(body, 1)[0]


def _write_review_ledger(text, name, raw_files):
    """stage5：写本批的七维评审账本（data/review/batchN.json）。

    为什么 fake 也要写：七维评审的判据是“举证必须出自原文”——夹具若绕过它，
    这段校验在生产里就永远没跑过（本项目最忌讳的假绿）。所以 fake 拿**真实原句**
    当举证，走的是与真实模型完全相同的校验路径。
    """
    from utils.review_ledger import DIM_CODES, AESTHETIC_CODES   # 单一事实源
    m = re.search(r"batch(\d+)", name or "")
    bi = int(m.group(1)) if m else 1
    chapters = []
    for f in raw_files:
        try:
            no = int(f.stem)
        except (TypeError, ValueError):
            continue
        body = read_text(f)
        # 1 句给七维，后 5 句给审美（互不相同，避免撞“一问一句”判据）
        quotes = _fake_quotes(body, 1 + len(AESTHETIC_CODES))
        q7 = quotes[0]
        aes = [{"q": code, "score": 9, "quote": q, "note": "（fake）"}
               for code, q in zip(AESTHETIC_CODES, quotes[1:])]
        chapters.append({
            "chapter": no,
            "summary": "（fake）测试用评审",
            "dims": [{"dim": c, "score": 9, "quote": q7, "note": "（fake）"}
                     for c in DIM_CODES],
            "aesthetic": aes,
        })
    p = Path("data/review") / ("batch%d.json" % bi)
    p.parent.mkdir(parents=True, exist_ok=True)
    write_text(p, json.dumps({"chapters": chapters}, ensure_ascii=False, indent=2))
    return p


def _copy_raw_to_checked(text, name=""):
    """stage5 fake：只把**本批** raw 复制到 checked（2026-11-04 修）。

    ⚠️ 旧实现无视批范围，把 `raw/` 全量复制过去 —— 单章重跑时这是**破坏性**的：
    范围外的章 checked 被原样覆盖，内容与 mtime 双双变化，下游据此判"上游改过、
    必须重算"，一次重跑把全书都算了一遍（`test_chapter_rerun` 的哈希判据当场红）。
    fake 的职责是"行为与真实模型同构"，不是"顺手把全书写一遍"。
    """
    src, out = [], []
    raw = Path("data/chapters/raw")
    targets = []
    if raw.exists():
        # 本批章节（任务文本里是 "- <绝对路径>.md" 行）；匹配不到就按全量算
        for m in re.finditer(r"^-\s+(\S+\.md)\s*$", text, re.M):
            p = Path(m.group(1))
            if p.exists() and p.parent.name == "raw":
                targets.append(p)
        if not targets:
            targets = sorted(raw.glob("*.md"))
        for f in targets:
            dst = Path("data/chapters/checked") / f.name
            dst.parent.mkdir(parents=True, exist_ok=True)
            write_text(dst, read_text(f))
            src.append(f)
            out.append(dst)
    batch = targets or src
    if batch:
        _write_review_ledger(text, name, batch)
    report = Path("data/outline/check_report.md")
    report.parent.mkdir(parents=True, exist_ok=True)
    if not report.exists():
        write_text(report, "# 逻辑检查报告\n\n## 问题清单\n-（fake：无问题）\n")
    return out


def _copy_checked_to_refined(text, name=""):
    """stage6 fake：只润**任务里点名的那几章**（2026-11-04 修）。

    范围来源按优先级：任务文件名 `_chNN.md`（真实 stage6 是一章一请求）→
    任务正文的“第 N 章”→ 认不出才退回全量（旧行为）。
    无视范围 = 单章重跑把全书 refined 重写一遍，与真实模型的行为不同构。
    """
    out = []
    m = re.search("全文写入: ([^ \\n]+)/NN[.]md", text)
    if m:
        refined_dir = Path(m.group(1))
    else:
        refined_dir = Path("data/chapters/refined")
    refined_dir.mkdir(parents=True, exist_ok=True)
    checked = Path("data/chapters/checked")
    files = sorted(checked.glob("*.md"))
    nos = set()
    mn = re.search(r"_ch(\d+)\.md$", name or "")
    if mn:
        nos.add(int(mn.group(1)))
    if not nos:
        nos = {int(x) for x in re.findall(r"第\s*(\d+)\s*章", text)}
    if nos:
        files = [f for f in files if f.stem.isdigit() and int(f.stem) in nos]
    for f in files:
        dst = refined_dir / f.name
        write_text(dst, read_text(f))
        out.append(dst)
    report = Path("data/outline/polish_report.md")
    report.parent.mkdir(parents=True, exist_ok=True)
    if not report.exists():
        # 分卷润色是**并发**跑的（stage6 polish=3，三卷同时进这里），三卷都写这一个
        # 文件 → Windows 上第二个线程撞同名 .tmp → PermissionError，整个阶段判失败
        # （2026-11-19 全链实测：stage6 直接抛，run 标 crashed）。
        # 这里内容恒定（“无修改”），谁写成算谁的，写不进去也不算错 —— 真实引擎下
        # 报告由 stage6 自己按卷写 polish_report_vol{N}.md 再合并，不经过这条路径。
        try:
            write_text(report, "# 润色修改清单\n\n无修改\n")
        except OSError:
            pass
    return out


def _write_generic(text):
    out = []
    for m in re.finditer("写入文件: ([^ \\n]+[.]md)", text):
        p = Path(m.group(1))
        p.parent.mkdir(parents=True, exist_ok=True)
        write_text(p, "（fake 产物）\n")
        out.append(p)
    if not out:
        m2 = re.search("写入: ([^ \\n]+[.]md)", text)
        if m2:
            p = Path(m2.group(1))
            p.parent.mkdir(parents=True, exist_ok=True)
            write_text(p, "（fake 产物）\n")
            out.append(p)
    return out


def _write_writeback_list(text):
    """成品回写（2026-12-27）：词条清单候选任务 → 写一份合法 JSON 清单。

    假客户端不猜人物名：用一个稳定的虚构名（书名 + “主角”），依据引文从
    任务书里的正文段落逐字抄第一句（这样依据校验在离线也能走通）。
    """
    m = re.search(r"写入文件:\s*(\S+\.json)", text)
    if not m:
        return []
    p = Path(m.group(1))
    templates = re.findall(r"^- (.+\.md)$", text, re.M)
    book_m = re.search(r"^- 书名：(.+)$", text, re.M)
    book = book_m.group(1).strip() if book_m else "未命名"
    chapters = re.findall(r"\[章：(.+?)｜段：(\d+)\] (.+)", text)
    items = []
    if chapters:
        ch, para, body = max(chapters, key=lambda x: len(x[2]))
        quote = body[:24]
        tpl = next((t for t in templates if "角色" in t),
                   templates[0] if templates else "")
        items.append({
            "name": book + "主角",
            "category": "角色",
            "action": "new",
            "basis": [{"chapter": ch, "paragraph": int(para), "quote": quote}],
            "template": tpl,
            "reason": "（假客户端）正文里出现的主要人物",
        })
    write_text(p, json.dumps({"items": items}, ensure_ascii=False))
    return [p]


def _write_writeback_fill(text):
    """成品回写（2026-12-27）：按模板填槽任务 → 给每个槽位一个合法值。

    字段值单行、内容槽位不含标题行 —— 结构回检在离线也能走通。
    """
    m = re.search(r"写入文件:\s*(\S+\.json)", text)
    if not m:
        return []
    p = Path(m.group(1))
    name_m = re.search(r"^- 词条：(.+?)（", text, re.M)
    name = name_m.group(1).strip() if name_m else "（假客户端）词条"
    slots = re.findall(
        r"^- id=(s\d+) \| kind=([a-z]+) \| label=(.*?) \| hint=(.*)$", text, re.M)
    values = {}
    for sid, kind, label, _hint in slots:
        if kind in ("field", "fm"):
            if label in ("正式名称", "名称", "书名", "词条名") and name:
                values[sid] = name
            elif label == "英文名":
                values[sid] = "（待补充）"
            else:
                values[sid] = "（假客户端）" + label
        else:
            values[sid] = "（假客户端）根据正文整理的内容。"
    write_text(p, json.dumps({"slots": values}, ensure_ascii=False))
    return [p]


def _fail_injected(name):
    """测试用失败注入（2026-11-17）：`NF_FAKE_FAIL_FILE` 指向的文件存在 → 本次任务失败。

    为什么要有：e2e 要验“整章重写失败 → 旧稿自动放回 raw/”这条数据安全网，
    而假引擎下 stage4 永远写得出达标正文，失败无法自然发生；只能显式注入。
    默认不设该环境变量（或文件不存在）→ 行为与以前完全一致。

    ⚠️ `run_task` 与 `run_task_stream` **两处都要判**：stage4 走的是
    `_run_task_safe`，它在客户端有 `run_task_stream` 时优先用流式 —— 只补非流式那一条
    等于注入从未生效（2026-11-17 实测：失败用例假绿，job 报 exit=0）。
    """
    at = os.environ.get("NF_FAKE_FAIL_FILE")
    if not at or not Path(at).exists():
        return None
    return {
        "exit_code": 1,
        "stdout_tail": "[fake] 注入失败（NF_FAKE_FAIL_FILE）: " + name,
        "tokens": 0,
        "tokens_out": 0,
        "cost_yuan": 0.0,
        "estimated": True,
        "provider": "fake",
        "model": "fake",
        "requests": 1,
        "stopped": False,
    }


class FakeClient:
    """与 HermesClient/OpenAICompatClient 同签名 run_task/write_task。"""

    provider = "fake"
    model = "fake"

    def _post_chat(self, messages, temperature=None, max_tokens=None):
        """单轮直调的假实现（2026-11-05）。

        为什么要有：走向生成 / 方向样例 / 定向改写候选都走 `client._post_chat`，
        而 FakeClient 只有 run_task → `--allow-fake` 下这些端点的 job 全是
        `AttributeError`，HTTP 层就永远只能测到“进 202”，测不到“出三张卡”。
        这里按提示词里要的字段名回对应的 JSON 形状，让整条链路可离线验。

        与真客户端同契约：返回 (text, usage, model, finish_reason)。
        """
        blob = "\n".join(str((m or {}).get("content") or "") for m in (messages or []))
        # 按提示词里**要求输出的字段名**分派（不用自然语言关键词 ——
        # “方向/候选”这类词在别的提示词里也会出现，误判会让用例以错形状失败）。
        # 讨论 AI 轮（2026-11-16）：判据要求 quote 必须逐字命中正文，
        # 所以这里**从消息里抄一句正文**当引文（正文用固定标记包着）。
        # 抄不到正文（这一章还没写）就走 outline 类证据 —— 与真客户端的
        # “没有正文时不许引原文”同一口径。
        if ("## 本批素材" in blob and "素材初筛助手" in blob
                and '"conflicts"' in blob and '"noise"' in blob):
            # 素材 AI 初筛（P1，2026-12-27）：从提示词里真实抽文件标签与首句，
            # 让“引文必须命中原文”的校验在离线下也有正例走通。
            files = re.findall(
                r"<<<素材开始：(.*?)>>>\n(.*?)\n<<<素材结束：\1>>>", blob, re.S)
            conflicts = []
            if len(files) >= 2:
                f1, t1 = files[0]
                f2, t2 = files[1]
                q1 = next((s.strip() for s in t1.splitlines() if s.strip()), "")
                q2 = next((s.strip() for s in t2.splitlines() if s.strip()), "")
                if q1 and q2 and q1 != q2:
                    conflicts.append({
                        "name": "（假客户端）候选",
                        "field": "说法",
                        "question": "这两份素材的同一件事说法不同，作者要选哪一版？",
                        "values": [
                            {"value": q1[:30], "file": f1, "quote": q1},
                            {"value": q2[:30], "file": f2, "quote": q2},
                        ],
                        "suggestion": "（假客户端）仅供参考",
                        "reason": "（假客户端）从两份文件各抄了首句",
                    })
            noise = []
            if files:
                f1, t1 = files[0]
                q1 = next((s.strip() for s in t1.splitlines() if s.strip()), "")
                if q1:
                    noise.append({
                        "file": f1,
                        "reason": "（假客户端）首句不足以当设定",
                        "quote": q1,
                    })
            payload = {"conflicts": conflicts, "noise": noise}
        elif ("## 固定章节版本" in blob and "## 作者勾选的对照资料" in blob
                and "== 本章正文开始 ==" in blob):
            # 章后检查（2026-12-23 卡 4 接线）：从提示词里抄勾选资料的编号与正文首句，
            # 每类有勾选就返回 1 条疑点（引文逐字命中、start 对得上），供 HTTP/e2e 离线验。
            m = re.search(r"== 本章正文开始 ==\s*\n(.*?)\n== 本章正文结束 ==", blob, re.S)
            body = m.group(1) if m else ""
            quote = ""
            start = 0
            for line in body.splitlines():
                s = line.strip()
                if s:
                    quote = s
                    start = body.find(s)
                    break
            found = {}
            for label in ("世界规则", "物品归属", "人物关系状态", "人物心理状态"):
                m2 = re.search(
                    r"### " + label + r"（\d+ 条）\s*\n(.*?)(?=\n### |\n未列在上面的|\n## 本章正文)",
                    blob, re.S)
                if m2:
                    found[label] = re.findall(r'"id":\s*"([^"]+)"', m2.group(1))
            findings = {k: [] for k in ("world_rules", "item_ownership",
                                        "relationship_state", "mental_state")}
            mapping = (("world_rules", "世界规则"), ("item_ownership", "物品归属"),
                       ("relationship_state", "人物关系状态"), ("mental_state", "人物心理状态"))
            if quote:
                for key, label in mapping:
                    got = found.get(label) or []
                    if got:
                        findings[key].append({
                            "message": "（假客户端）这一处可能与勾选的资料不一致，请作者判断",
                            "source_ids": [got[0]],
                            "quote": quote,
                            "start": start,
                        })
            payload = {"findings": findings, "mental_state_suggestion": None}
        elif '"rollback"' in blob and '"questions"' in blob:
            # 写作讨论问答（2026-12-30，问卷 1230 D3=B）：AI 出题。
            # 从提示词里读“本次请出 N 道题”，按 N 出（上限 12 —— 足够验证
            # “不再 ≤6 / 题量放大”的路径，又不至于让单测/ e2e 变慢）。
            # 题干按本卷范围带前缀（book / general），否则总则出题会与书内出题
            # 撞上“已答的题不要重问”的去重规则（相同题干会被丢弃）。
            tag = "总则" if re.search(r"本卷范围：\s*总则", blob) else "本书"
            m = re.search(r"本次请出\s*(\d+)\s*道题", blob)
            try:
                n = int(m.group(1)) if m else 3
            except (TypeError, ValueError):
                n = 3
            n = max(1, min(n, 12))
            qs = []
            for i in range(1, n + 1):
                qs.append({
                    "id": "Q%d" % i,
                    "nav": ["基调", "人物", "结构"][(i - 1) % 3],
                    "ask": "第 %d 个要定的事（%s）：故事走向选哪一种？" % (i, tag),
                    "now": "现在还没有定；写作任务书里由模型自己猜（假客户端）",
                    "options": [
                        {"k": "A", "t": "走向甲", "d": "是什么：保守推进；代价：张力偏低",
                         "daily": "明天写出来的章节更稳、更平",
                         "rollback": "改选 B 即可，已写章节不受影响"},
                        {"k": "B", "t": "走向乙", "d": "是什么：冒险推进；代价：返工风险高",
                         "daily": "明天会出现更大冲突的章节",
                         "rollback": "改回 A 即可，旧章可重跑"},
                    ],
                    "opinion": "A：主角前 3 章都靠保守选择推进（data/setting/setting.json 假客户端）",
                    "notAnswer": "不答：写作时按模型自己猜，容易偏",
                    "line": "选 A 后，出现与保守推进相反的章节走向即违约",
                    "src": "讨论《测试讨论》第 1 轮：作者原话（假客户端）",
                    "look": "",
                })
            payload = {"title": "（假客户端）写作问答第 1 卷", "questions": qs}
        elif '"rollback"' in blob and '"question"' in blob:
            # 写作讨论问答（2026-12-30）：重摆一题选项（再摆几个 / 撕题反问后重出）
            payload = {"question": {
                "ask": "（重摆版）这道题要怎么定？",
                "now": "（假客户端）现状：这一条还没定",
                "options": [
                    {"k": "A", "t": "新选项甲", "d": "是什么 + 代价（假客户端）",
                     "daily": "明天会看到保守的一版", "rollback": "改选 B 即可"},
                    {"k": "B", "t": "新选项乙", "d": "是什么 + 代价（假客户端）",
                     "daily": "明天会看到冒险的一版", "rollback": "改回 A 即可"},
                ],
                "opinion": "A：理由 1 条（data/setting/setting.json 假客户端）",
                "notAnswer": "不答：按旧选项硬写",
                "line": "选 A 后与保守取向相反即违约",
                "src": "讨论《测试讨论》第 1 轮：作者原话（假客户端）",
                "nav": "基调",
            }}
        elif '"stance"' in blob or '"evidence"' in blob:
            m = re.search(r"<<<本章正文开始>>>\s*\n(.*?)\n<<<本章正文结束>>>", blob, re.S)
            if m:
                body = m.group(1).strip()
                first = re.split(r"(?<=[。！？!?])", body)[0].strip() if body else ""
                ev = [{"kind": "quote", "quote": first, "why": "首句交代了场面（假客户端）"}]
            else:
                ev = [{"kind": "outline", "quote": "", "name": "本章大纲",
                       "why": "这一章还没有正文，只能按大纲谈（假客户端）"}]
            payload = {
                "text": "这一轮先说结论：现在的写法把冲突压在了场面里，读者看不到代价。"
                        "建议把代价提前落到人物身上，让第一段就有一个必须回答的问题。",
                "stance": "push",
                "evidence": ev,
                "decision": "这一段的冲突要不要提前？",
                "action": {"kind": "suggest_edit",
                           "target": {"para_index": 1, "quote": (ev[0].get("quote") or "")},
                           "why": "把代价前置，读者才有等待的理由"},
                "options": [
                    {"id": "A", "label": "把代价前置到第一段",
                     "diff4": {"剧情": "第一段就抛出必须回答的问题",
                               "角色": "主角立刻露出软肋",
                               "伏笔账": "第一段那句先当伏笔留着",
                               "代价": "开头更重，牺牲一小段缓冲"},
                     "risk_flags": ["开头可能太重"], "insufficient_basis": False},
                    {"id": "B", "label": "把代价留到章末",
                     "diff4": {"剧情": "冲突压后，章末一次爆开",
                               "角色": "主角前期显得在回避",
                               "伏笔账": "把等待的理由埋到章末",
                               "代价": "前段张力偏低"},
                     "risk_flags": [], "insufficient_basis": False},
                    {"id": "C", "label": "不改结构，只换一个细节",
                     "diff4": {"剧情": "走向不变，只换一个细节",
                               "角色": "人物动机不动",
                               "伏笔账": "无",
                               "代价": "改动最小，可能治标不治本"},
                     "risk_flags": ["治标不治本"], "insufficient_basis": True},
                ],
                "needs_author": True,
            }
        elif '"candidates"' in blob:
            payload = {"candidates": [
                {"text": "候选 %d 的内容。" % i, "why": "理由 %d" % i}
                for i in (1, 2, 3)]}
        elif '"variants"' in blob:
            payload = {"variants": [
                {"title": "方案 %d" % i,
                 "hook": "第一画面 %d" % i,
                 "spine": "主线 %d" % i,
                 "conflict": "冲突 %d" % i,
                 "tone": "基调 %d" % i,
                 "risk": "代价 %d" % i,
                 "chapters_hint": "前 3 章 %d" % i}
                for i in (1, 2, 3)]}
        elif '"samples"' in blob:
            texts = [
                "阿禾在药柜夹层里摸到那本账本。他没有立刻抽出来，先用指腹沿封皮刮了一圈，"
                "确认没有夹着别的东西。前堂有人咳嗽，他把抽屉推回去，装作在找一味药。",
                "阿禾在药柜夹层里摸到那本账本。他跪坐在地砖上，一页页翻过去，"
                "父亲的字从工整变成潦草，最后一页只剩半个名字。读到第三遍才发现自己在屏气。",
                "“你在找什么？”母亲在里屋问。阿禾在药柜夹层里摸到那本账本，"
                "手指按住那个硬角，说在找秤砣。他没有开灯，把账本塞进怀里，"
                "听见自己的心跳比脚步还响。",
            ]
            payload = {"samples": [
                {"label": ["冷峻白描", "内聚焦慢镜", "对话推进"][i],
                 "text": texts[i],
                 "why": ["适合冷硬悬疑：不解释、只给动作",
                         "适合心理向：把时间压在一页纸上",
                         "适合人物关系向：让台词带出压力"][i]}
                for i in range(3)]}
        else:
            # 认不出来的提示词**不许假装成功**（2026-11-05）：早先这里回 `{"ok": true}`，
            # 于是成书提炼这类"要模型出结构化结果"的链路在假客户端下拿到一个空壳 JSON，
            # 跑完还报"提炼完成 3 章、角色 0"—— 正是用例里那条"不静默空跑"要防的事。
            raise RuntimeError(
                "[fake_client] 这个任务没有离线假实现（只模拟方向样例 / 开局方案 / "
                "字段候选三种单轮调用）：测这条链路请改用直连引擎（direct）连真模型，"
                "或者先跑预演（dry-run）看调用数。")
        text = json.dumps(payload, ensure_ascii=False)
        return text, {"prompt_tokens": 100, "completion_tokens": 50}, "fake", "stop"

    def _post_chat_stream(self, messages, temperature=None, max_tokens=None,
                          on_chunk=None, stop_flag=None):
        """流式假实现（2026-11-16，讨论 AI 轮用）。

        为什么必须真有：讨论轮靠 `stop_flag` 才能"让 AI 闭嘴"。假客户端如果没有
        流式接口，`discuss_ai.call_model` 会退回整块回放（不可中断），于是
        "停止"那条用例在 --allow-fake 下永远测不到 —— 判据必须能变红。

        按 20 字一块回放；每块之前查一次 stop_flag（与真客户端的逐块检查同语义）。
        中止时返回**已经生成的部分**（真客户端也是这样：已计费的 token 收不回来）。
        """
        text, usage, model, finish = self._post_chat(messages, temperature, max_tokens)
        # 可选的块间延迟：GET 真机验收要能在"AI 还在说"的时候点停止。
        # 假客户端否则毫秒级跑完，停止按钮永远来不及按 —— 那条判据就没法变红。
        # 用环境变量而不是参数：只有 e2e 需要它，单元用例不该因此变慢。
        try:
            delay = max(0.0, float(os.environ.get("NF_FAKE_STREAM_DELAY_MS") or 0)) / 1000.0
        except ValueError:
            delay = 0.0
        i = 0
        step = 20
        while i < len(text):
            if stop_flag and stop_flag():
                return text[:i], usage, model, "stopped"
            if on_chunk:
                on_chunk(text[i:i + step])
            i += step
            if delay:
                time.sleep(delay)
        return text, usage, model, finish

    def write_task(self, task_dir, name, content):
        task_dir = Path(task_dir)
        task_dir.mkdir(parents=True, exist_ok=True)
        path = task_dir / name
        write_text(path, content)
        return path

    def run_task(self, task_file, workdir=None, model=None, session_id=None):
        path = Path(task_file)
        text = read_text(path)
        name = path.name
        _fail = _fail_injected(name)
        if _fail is not None:
            return _fail
        stdout_override = None
        if name.startswith("stage1_scraps"):
            written = _write_scraps_merge(text)
        elif name.startswith("stage1"):
            written = _write_setting(text)
        elif name.startswith("stage2"):
            written = _write_global(text)
        elif name.startswith("stage3"):
            written = _write_chapter_outlines(text)
        elif name.startswith("stage4_ch"):
            written = _write_chapter(text, name)
        elif name.startswith("chapter_review"):
            written, stdout_override = _write_review_report(text)
        elif name.startswith("writeback_list"):
            written = _write_writeback_list(text)
        elif name.startswith("writeback_fill"):
            written = _write_writeback_fill(text)
        elif name.startswith("batch_refine"):
            written = _refine_chapter(text)
        elif name.startswith("stage5_proofread"):
            written, stdout_override = _write_proofread_findings(text)
        elif name.startswith("stage5"):
            written = _copy_raw_to_checked(text, name)
        elif name.startswith("stage6"):
            written = _copy_checked_to_refined(text, name)
        else:
            written = _write_generic(text)
        est_in = max(1000, len(text) * 2 // 5)
        return {
            "exit_code": 0,
            "stdout_tail": stdout_override or ("（fake）已写出: " + ", ".join(str(x) for x in written)),
            "tokens": est_in,
            "tokens_out": max(500, est_in // 3),
            "cost_yuan": 0.0,
            "estimated": True,
            "provider": "fake",
            "model": "fake",
            "requests": 1,
        }

    def run_task_stream(self, task_file, on_piece, stop_flag, workdir=None, model=None,
                        session_id=None):
        """Fake 流式：模拟逐字符输出。

        `session_id` 签名同构用（假客户端没有会话概念）。
        """
        import time
        path = Path(task_file)
        text = read_text(path)
        name = path.name
        _fail = _fail_injected(name)
        if _fail is not None:
            return _fail
        if name.startswith("stage1_scraps"):
            written = _write_scraps_merge(text)
        elif name.startswith("stage1"):
            written = _write_setting(text)
        elif name.startswith("stage2"):
            written = _write_global(text)
        elif name.startswith("stage3"):
            written = _write_chapter_outlines(text)
        elif name.startswith("stage4_ch"):
            written = _write_chapter(text, name)
        elif name.startswith("chapter_review"):
            written, _ = _write_review_report(text)
        elif name.startswith("writeback_list"):
            written = _write_writeback_list(text)
        elif name.startswith("writeback_fill"):
            written = _write_writeback_fill(text)
        elif name.startswith("batch_refine"):
            written = _refine_chapter(text)
        elif name.startswith("stage5_proofread"):
            written, _ = _write_proofread_findings(text)
        elif name.startswith("stage5"):
            written = _copy_raw_to_checked(text, name)
        elif name.startswith("stage6"):
            written = _copy_checked_to_refined(text, name)
        else:
            written = _write_generic(text)
        # 模拟流式输出
        msg = "（fake 流式）已写出: " + ", ".join(str(x) for x in written)
        for ch in msg:
            if stop_flag and stop_flag():
                break
            on_piece(ch)
            time.sleep(0.02)
        est_in = max(1000, len(text) * 2 // 5)
        return {
            "exit_code": 0,
            "stdout_tail": msg,
            "tokens": est_in,
            "tokens_out": max(500, est_in // 3),
            "cost_yuan": 0.0,
            "estimated": True,
            "provider": "fake",
            "model": "fake",
            "requests": 1,
            "stopped": bool(stop_flag and stop_flag()),
        }
