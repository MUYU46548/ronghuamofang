# -*- coding: utf-8 -*-
"""指到即到（2026-11-02，一期 F07）。

## 要治的病

缺陷单只说"第 3 段命中 XX 规则"，正文在右边几百段里 —— 人得自己找。
"改一处"的链条在这里断了：看见了问题，但找不到那句话。

## 判据（前端无 DOM，取"结构 + 接线"口径；真行为要打包后跑客户端）

- J1 缺陷行能点到，且点击会调定位
- J2 正文段落带锚点（`data-para`），能滚过去
- J3 点到的那一段有高亮样式（滚过去了看不出来也不行）
- J4 能带着这一段跳到段落精修工作台（跨页签）
- J5 段落面板接得住（focus → 自动载入该章并选中那一段）
- J6 同一段再点一次也要生效（用时间戳，否则 watch 不触发）

用法：python tests/unit/test_goto_paragraph.py
"""
import io
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = Path(__file__).resolve().parents[2]
PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  → " + str(detail)[:200]) if detail else ""))


#: 高亮样式可以出现在两种地方（写哪种都算数）：
#:   ① `<style>` 块里的 CSS 规则（2026-11 之前的旧写法：`.judge-para-body.judge-para-focus{…}`）
#:   ② 模板上的 Tailwind 工具类（F4 迁移后的现写法：
#:      `'judge-para-focus -ml-1.5 rounded bg-[color:var(--viz-note-bg)] …'`）
#: 判据要守的是**"滚过去看得见"**，不是"必须写在 CSS 块里" ——
#: 只认 ① 会让 F4 迁移后的正确实现被判红（2026-12-02 实测就是这么红的）。
_FOCUS_CLASS_ATTR = "judge-para-focus"


def _has_focus_style(src):
    """`judge-para-focus` 旁边是否真的挂了视觉样式（不是只有一个裸类名）。"""
    if "judge-para-body.judge-para-focus" in src or ".judge-para-focus {" in src:
        return True
    # ② 模板工具类：在含 judge-para-focus 的那一行里，必须出现至少一个视觉工具类
    visual = ("bg-", "shadow-", "outline", "ring-", "border-", "rounded")
    for line in src.splitlines():
        if _FOCUS_CLASS_ATTR in line and "judge-para-body" not in line.split(_FOCUS_CLASS_ATTR)[0]:
            if any(v in line for v in visual):
                return True
    return False


def main():
    print("=" * 66)
    print("指到即到")
    print("=" * 66)

    judge = (ROOT / "console" / "src" / "JudgePanel.vue").read_text(encoding="utf-8")

    check("J1 缺陷行点得到，且点击会定位",
          'focusPara(d.paragraph_index)' in judge,
          "点击处理器里没有 focusPara")
    check("J2 正文段落有锚点 data-para",
          ':data-para="p.paragraph_index"' in judge)
    check("J2 会滚到那一段", "scrollIntoView" in judge)
    check("J3 命中的段落有高亮样式",
          "judge-para-focus" in judge and _has_focus_style(judge),
          "只有 class 没有样式，等于滚过去看不见")
    check("J4 能带着这一段去精修", "去精修这一段" in judge and 'emit("goto-paragraph"' in judge)

    app = (ROOT / "console" / "src" / "App.vue").read_text(encoding="utf-8")
    check("J4 App 接了 goto-paragraph 事件",
          '@goto-paragraph="gotoParagraph"' in app)
    check("J4 切到精修页签", 'switchTab("refine")' in app or "switchTab('refine')" in app)
    check("J4 把位置传给段落面板", ':focus="refineFocus"' in app)
    check("J6 带时间戳（同一段再点也生效）", "at: Date.now()" in app)

    panel = (ROOT / "console" / "src" / "ParagraphRefinePanel.vue").read_text(encoding="utf-8")
    check("J5 面板声明了 focus", "focus: { type: Object" in panel)
    check("J5 watch 住 focus", "watch(() => props.focus" in panel)
    check("J5 自动载入该章", "await loadParagraphs(f.chapter)" in panel)
    check("J5 自动选中那一段", "selectPara(f.index)" in panel)

    print("-" * 66)
    print("通过 %d / 失败 %d" % (len(PASS), len(FAIL)))
    if FAIL:
        print("未通过：" + "、".join(FAIL))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
