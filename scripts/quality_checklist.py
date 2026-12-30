# -*- coding: utf-8 -*-
"""章节质量验收 checklist（防止明鉴悲剧：五十万字债）。

用法：
    python scripts/quality_checklist.py              # 检查当前书档
    python scripts/quality_checklist.py --chapter 3  # 检查指定章节

检查维度：
1. 结构完整性：章节文件存在、非空、有段落
2. 逻辑一致性：无明显矛盾（时间线、角色行为）
3. 角色一致性：角色名与设定集匹配
4. 字数达标：章节字数在目标范围内
5. 大纲对齐：章节内容与逐章大纲匹配
6. 退化检测：无复读填充、思考残片、元话语
"""
import argparse
import json
import re
import sys
from pathlib import Path

import os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from utils.config_io import load_config_yaml

ROOT = Path(__file__).resolve().parents[1]
SETTING = ROOT / "data" / "setting" / "setting.json"
CHAPTERS = ROOT / "data" / "chapters" / "refined"
CHAPTERS_RAW = ROOT / "data" / "chapters" / "raw"
OUTLINE = ROOT / "data" / "outline" / "chapters"
PROJECT = ROOT / "config" / "project.yaml"


def count_cn_words(text):
    """字数口径见 `utils/word_count.py`：只计汉字（唯一实现，勿在此另写一份）。"""
    from utils.word_count import count_cn_words as _c
    return _c(text)


def check_structure(chapter_file, chapter_no):
    """检查1：结构完整性。"""
    issues = []
    if not chapter_file.exists():
        return [f"第{chapter_no}章文件不存在"]
    text = chapter_file.read_text(encoding="utf-8")
    if len(text.strip()) < 100:
        issues.append(f"第{chapter_no}章过短（{len(text)}字符）")
    if "\n\n" not in text:
        issues.append(f"第{chapter_no}章无段落分隔")
    return issues


def check_degeneration(text, chapter_no):
    """检查2：退化检测。"""
    issues = []
    # 复读填充：同一段落重复3次以上
    lines = text.split("\n")
    for i in range(len(lines) - 2):
        if lines[i].strip() and lines[i] == lines[i + 1] == lines[i + 2]:
            issues.append(f"第{chapter_no}章第{i}行有复读填充")
            break
    # 思考残片
    if "reasoning_content" in text or "thinking" in text.lower():
        issues.append(f"第{chapter_no}章含思考残片")
    # 元话语拒答
    if "原稿内容缺失" in text or "基于已有信息无法处理" in text:
        issues.append(f"第{chapter_no}章含元话语拒答")
    # 无段落换行
    if text.count("\n") < 3:
        issues.append(f"第{chapter_no}章无段落换行")
    return issues


def check_forbidden_phrases(text, chapter_no):
    """OB35 用户点名的禁忌句/垃圾句：出现即失败（不许只警告）。"""
    try:
        from utils.forbidden_phrases import issues as _fp_issues
        return _fp_issues(text, "第%d章" % chapter_no)
    except Exception as e:                                    # noqa: BLE001
        # 读不到/跑不起来不许当成“通过”（S-09）
        return ["第%d章 禁忌句检查没跑起来（%s: %s）—— 不当作通过"
                % (chapter_no, type(e).__name__, str(e)[:120])]


def check_style_violations(text, chapter_no):
    """破折号/省略号滥用 + 叙述碎段（2026-12-29，用户反馈 3/4）。

    判据只有一份：`utils.prose_metrics.style_violations`（阈值与实测定标写在那里），
    导出前 `export_check.check_merged_md` 也调同一个函数 —— 两个入口同一把尺。
    """
    try:
        from utils.prose_metrics import style_violations as _sv
        verdict = _sv(text)
        issues = ["第%d章 %s" % (chapter_no, e) for e in verdict.get("errors", [])]
        for sample in verdict.get("samples", [])[:3]:
            issues.append("第%d章 碎段样本：%s" % (chapter_no, sample))
        return issues
    except Exception as e:                                    # noqa: BLE001
        return ["第%d章 标点密度/碎段检查没跑起来（%s: %s）—— 不当作通过"
                % (chapter_no, type(e).__name__, str(e)[:120])]


def check_consistency(text, chapter_no, setting, require_character=True):
    """检查3：角色一致性。

    2026-10-19（P3）：优先读**一致性账本** `data/state/story_state.json`。
    账本里有跨章累计的事件（死亡 / 物品 / 时间锚），能判"第 3 章又出现了第 2 章
    已经死的人"这类硬伤 —— 旧实现只判"本章有没有提到任一已知角色"，
    等于函数在、判据空。

    账本不存在（没跑过带账本的 stage4）时**退回旧判据**：
    不能让一堆老工作区因为没账本而突然全红。
    """
    issues = []
    ledger = ROOT / "data" / "state" / "story_state.json"
    if ledger.exists():
        try:
            data = json.loads(ledger.read_text(encoding="utf-8"))
            # 账本存在但**一条事件都没有** = 还没扫过章节（空壳），
            # 这时不能接管 —— 否则旧判据被一个空账本静默架空。
            if data.get("events"):
                for c in data.get("conflicts") or []:
                    if c.get("chapter") == chapter_no and c.get("level") == "conflict":
                        issues.append("第%d章一致性冲突（%s）：%s"
                                      % (chapter_no, c.get("code"), c.get("detail")))
                return issues
        except Exception:                                      # noqa: BLE001
            pass                                               # 账本坏了退回旧判据

    if not setting.exists():
        return []
    data = json.loads(setting.read_text(encoding="utf-8"))
    characters = data.get("characters", [])
    # 检查是否提及了不存在的角色
    known_names = {c.get("name", "") for c in characters if c.get("name")}
    # 简单检查：如果设定集有角色，但章节一个都没提到
    # 散文/散文集没有角色 —— 这条判据对它是误报（文体见 utils/writing_form.py）
    if require_character and known_names and len(known_names) > 2:
        mentioned = sum(1 for name in known_names if name in text)
        if mentioned == 0 and len(text) > 500:
            issues.append(f"第{chapter_no}章未提及任何已知角色")
    return issues


def check_word_count(text, chapter_no, project):
    """检查4：字数达标。

    ## 两条判据（2026-10-18 补第二条，2026-11-04 修第一条的口径）

    1. **每章均摊的半数**：均摊值优先取 `system.yaml` 的 `chapter.target_words`
       中位（单章口径才是字数闸门该用的尺），拿不到才回落
       `book.target_words / chapters`。2026-11-04 之前一律用后者 —— 全书目标
       与章数一旦不同步（骨架曾是 9000 字 / 3 章；12 章的书按 30 万算均摊
       25000），合格的 7000 字章会被判“字数不足”，闸门成了噪音。
    2. **配置的单章下限**：`system.yaml` 的 `chapter.target_words[0]`。
       旧实现只看均摊值 —— 实测《雾港核心》book.target_words=9000 / chapters=3
       → 均摊 3000、门槛 1500，于是 2033 字的章**直接过检**，用户判定
       “一章两三千字根本不合格”。收尾闸门必须与写作阶段用的是**同一把尺**。
    """
    issues = []
    if not project.exists():
        return []
    proj = load_config_yaml(project)
    target = proj.get("book", {}).get("target_words", 9000)
    chapters = proj.get("book", {}).get("chapters", 10)
    per_chapter = target // max(chapters, 1)
    actual = count_cn_words(text)

    # 单章口径先读（2026-11-04，试跑 P1-2）：`book.target_words` 是**全书**目标，
    # 它和章数一旦不一致（安装包骨架曾是 9000 字 / 3 章，或用户改章数不改总量），
    # 均摊值就会离谱 —— 12 章的书按 300000 算，均摊 25000，一道 7000 字的合格章
    # 会被判“字数不足”。有单章区间时以它为准，总量只当参考。
    sys_low = sys_high = 0
    sys_yaml = ROOT / "config" / "system.yaml"
    if sys_yaml.exists():
        try:
            sys_cfg = load_config_yaml(sys_yaml) or {}
            tw = ((sys_cfg.get("chapter") or {}).get("target_words")) or []
            # 容错：老 bug 曾把 target_words 写成 dict（{low, high}）而非列表。
            # 这里按形态分别取，坏形态一律跳过判据（不误报，也不假装有闸门）。
            if isinstance(tw, dict):
                sys_low = int(tw.get("low") or 0)
                sys_high = int(tw.get("high") or 0)
            elif isinstance(tw, (list, tuple)) and len(tw) >= 1:
                sys_low = int(tw[0])
                sys_high = int(tw[1]) if len(tw) > 1 else 0
        except Exception:                                    # noqa: BLE001
            sys_low = sys_high = 0
    if sys_low and sys_high:
        per_chapter = (sys_low + sys_high) // 2

    if actual < per_chapter * 0.5:
        issues.append(f"第{chapter_no}章字数不足（{actual}/{per_chapter}）")

    # 判据 2：单章下限（读不到 system.yaml 时静默跳过 —— 收尾闸门不该因
    # “没有 system.yaml”而误报，但也**不因此放宽**：有值就必须过）。
    if sys_low and actual < sys_low:
        issues.append(f"第{chapter_no}章字数低于配置下限（{actual}/{sys_low}，"
                      f"见 config/system.yaml 的 chapter.target_words）")
    return issues


def check_outline_alignment(text, chapter_no):
    """检查5：大纲对齐。"""
    issues = []
    outline_file = OUTLINE / f"{chapter_no:02d}.md"
    if not outline_file.exists():
        return []
    outline = outline_file.read_text(encoding="utf-8")
    # 简单检查：大纲中的关键词是否出现在章节中
    keywords = re.findall(r'\*\*([^*]+)\*\*', outline)
    if keywords:
        matched = sum(1 for kw in keywords if kw in text)
        if matched == 0:
            issues.append(f"第{chapter_no}章与大纲关键词不匹配")
    return issues


def main():
    # 控制台安全网：本脚本不 import utils（纯 stdlib），故显式调一次 ——
    # stdout 被管道捕获（GUI/Electron spawn、后台任务）时是 cp936，而通过行含
    # ✓/✗ 不在 GBK 里 → UnicodeEncodeError → **门禁明明通过却退 1**（假红），
    # 而 orchestrator 的 gates.quality_gate 正是靠退出码阻断"全部完成"。
    from utils.console import ensure_utf8_stdout
    ensure_utf8_stdout()
    parser = argparse.ArgumentParser(description="章节质量验收 checklist")
    parser.add_argument("--chapter", type=int, help="只检查指定章节")
    parser.add_argument("--allow-missing", action="store_true",
                        help="把“产物缺失”降级为**明确标注的跳过**（探索期/只写了前几章时用）。"
                             "默认缺失即失败：跑完却缺文件绝不算通过。")
    args = parser.parse_args()

    if not PROJECT.exists():
        print("ERROR: config/project.yaml 不存在")
        sys.exit(1)
    proj = load_config_yaml(PROJECT)
    total_chapters = proj.get("book", {}).get("chapters", 10)

    if args.chapter:
        chapters = [args.chapter]
    else:
        chapters = list(range(1, total_chapters + 1))
    if not chapters:
        # 空集合 = 什么都没验 → 不许"全过"（vacuous truth 是门禁最阴的假绿）
        print("ERROR: 没有可验收的章节（config/project.yaml 的 book.chapters 为 0？）")
        sys.exit(1)

    # 文体（2026-10-20）：决定"未提角色"这条判据要不要跑
    from utils import writing_form as _wf
    _form_app = _wf.applicability(proj)
    _require_character = _form_app.get("must_mention_character", True)
    if _form_app.get("warning"):
        print("[quality] " + _form_app["warning"])
    if not _require_character:
        print("[quality] 文体：%s —— 跳过“未提及角色”判据" % _form_app["label"])

    print(f"章节质量验收 checklist（共 {len(chapters)} 章）")
    print("=" * 60)

    all_pass = True
    missing = []
    # 逐章问题清单（2026-11-19）：落盘给"要你定的事"读 —— 清单未过原本只在控制台打
    # `[FAIL]` + 退 1，界面上分不出"这一章该怎么处理"。issue_map 只是收集，不改判定。
    issue_map = []
    for ch in chapters:
        chapter_file = CHAPTERS / f"{ch:02d}.md"
        if not chapter_file.exists():
            chapter_file = CHAPTERS_RAW / f"{ch:02d}.md"
        if not chapter_file.exists():
            # ⚠️ 2026-10-03（用户拍板）：**产物缺失一律失败**。
            # 旧实现这里只打一行 `[SKIP] 文件不存在` 就 continue，`all_pass` 保持 True
            # → 末尾照打“全部章节通过验收 ✓”并退 0。而本脚本是 orchestrator 的收尾闸门
            # （gates.quality_gate），于是"跑了但没落盘"这种最该拦的情形被盖了绿灯。
            # 产物存在 ≠ 合格（那要靠下面的逐项检查）；但**产物缺失一定不合格**。
            missing.append(ch)
            if args.allow_missing:
                print(f"\n第{ch}章: [SKIP] 产物缺失（--allow-missing 放行，**未经验收**）")
                continue
            all_pass = False
            print(f"\n第{ch}章: [FAIL] 产物缺失 —— 该章没有任何落盘文件")
            print(f"  - 既无 {CHAPTERS.relative_to(ROOT).as_posix()}/{ch:02d}.md，"
                  f"也无 {CHAPTERS_RAW.relative_to(ROOT).as_posix()}/{ch:02d}.md")
            print("  - “跑过但没落盘”= 失败（截断丢弃 / 子会话异常 / 被删）；"
                  "确属还没写到这一章，请显式加 --allow-missing（届时会标注为未验收）")
            continue

        text = chapter_file.read_text(encoding="utf-8")
        issues = []
        issues.extend(check_structure(chapter_file, ch))
        issues.extend(check_degeneration(text, ch))
        issues.extend(check_forbidden_phrases(text, ch))
        issues.extend(check_style_violations(text, ch))
        issues.extend(check_consistency(text, ch, SETTING,
                                        require_character=_require_character))
        issues.extend(check_word_count(text, ch, PROJECT))
        issues.extend(check_outline_alignment(text, ch))

        if issues:
            all_pass = False
            issue_map.append({"chapter": ch, "issues": list(issues)})
            print(f"\n第{ch}章: [FAIL]（{len(issues)} 个问题）")
            for issue in issues:
                print(f"  - {issue}")
        else:
            print(f"\n第{ch}章: [PASS]")

    # ---- 回归锚 / 作者原句锁定（P0-3 第一刀，2026-12-30）：只读，不过关退 1 ----
    # 与 stage7 / /export/word 共用 utils.anchor_guard；未配置 = 未生效（不是通过）。
    try:
        from utils import anchor_guard as _anchor
        if args.chapter:
            _ar = _anchor.check_chapter(ROOT, args.chapter)
        else:
            _ar = _anchor.check_book(ROOT)
        if not _ar.get("active"):
            print("\n[quality] " + _anchor.summary(_ar))
            _ar_issues = []
        elif _ar.get("ok"):
            print("\n[quality] " + _anchor.summary(_ar))
            _ar_issues = []
        else:
            _ar_issues = list(_ar.get("issues") or [])
            all_pass = False
            print("\n[quality] 回归锚 / 作者原句锁定未通过（%d 项）：" % len(_ar_issues))
            for it in _ar_issues:
                print("  - %s" % (it.get("detail") or ""))
                issue_map.append({
                    "chapter": it.get("chapter") if it.get("chapter") is not None else "book",
                    "issues": ["回归锚/原句锁定：" + str(it.get("detail") or "")],
                })
    except Exception as e:                                      # noqa: BLE001
        all_pass = False
        print("\n[quality] 回归锚 / 作者原句锁定检查没跑起来（%s: %s）—— 不当作通过"
              % (type(e).__name__, str(e)[:120]))
        issue_map.append({"chapter": "book",
                          "issues": ["回归锚/原句锁定检查没跑起来"]})

    # 逐章问题落盘（2026-11-19）：给 `utils/ask.collect_quality_questions` 读，
    # 让"清单没过"在界面"要你定的事"里变成可作答的问题（重写/按现状收/先放着）。
    # 只写 data/review/ 下的报告文件，不改判定、不碰稿子；写不进去也不影响验收结论。
    for ch in missing:
        issue_map.append({"chapter": ch,
                          "issues": ["产物缺失：data/chapters/{raw,refined} 都没有这一章"]})
    try:
        out = ROOT / "data" / "review" / "quality.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps({"ok": all_pass, "chapters": issue_map},
                                  ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError as e:                                        # noqa: BLE001
        print("[quality] 问题清单未落盘（不影响验收）：%s" % e)

    # 病灶词（⑦，2026-10-27 从 SP-1024 成书提炼工具箱集成）：**只报告、不阻断**。    # 为什么不做成门禁：词表命中 ≠ 写坏（"微微一笑"一章出现一次很正常），
    # 做成硬门只会误伤合格稿；密度与排行交给人看。
    try:
        from utils.cliche_scan import scan_chapter, top_hits
        print("\n病灶词扫描（只报告，不阻断验收）")
        any_hit = False
        for ch in chapters:
            if ch in missing:
                continue
            try:
                rep = scan_chapter(ch, root=ROOT)
            except Exception:                                 # noqa: BLE001
                continue
            hits = top_hits(rep, 3)
            if not hits:
                continue
            any_hit = True
            top = "、".join("%s×%d" % (w, c) for w, c in hits)
            print("  第%d章：%d 次 · %s/千字 · %s"
                  % (ch, rep["总命中次数"], rep["平均密度每千字"], top))
        if not any_hit:
            print("  （无命中）")
    except Exception as e:                                      # noqa: BLE001
        print("[quality] 病灶词扫描跳过：%s: %s" % (type(e).__name__, e))

    print("\n" + "=" * 60)
    if all_pass:
        if missing:
            # 不许把"跳过"说成"通过"（旧实现的病根就是这两句话糊在一起）
            print(f"全部章节处理完毕，但其中 {len(missing)} 章产物缺失、**未经验收**："
                  + "、".join(str(c) for c in missing))
            print("（--allow-missing 已放行；这批章节不能算验收通过）")
        else:
            print("全部章节通过验收 ✓")
        sys.exit(0)
    else:
        if missing:
            print(f"有 {len(missing)} 章**产物缺失**（跑完却没落盘），另有章节未通过检查")
        print("部分章节未通过，请修复后再继续")
        sys.exit(1)


if __name__ == "__main__":
    main()
