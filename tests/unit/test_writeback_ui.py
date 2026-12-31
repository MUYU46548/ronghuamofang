# -*- coding: utf-8 -*-
"""成品回写界面 + 共用编辑器的结构判据（2026-12-31，M1/M3=A）。

钉住的是“别退回旧样子”的几条：
  · 成品回写用 UiEditor（原生 textarea 内核 + 左右对照），不再只是一个 18 行等宽框；
  · 字号只用 12 / 13 / 15 / 18 四档，组件里没有裸 hex、没有 window.confirm；
  · 三栏 / 队列 / 草稿 / 库内参考 / 详情 / 全选 的读屏名与 e2e 钩子还在；
  · Markdown 三处只留一套 `.md-content`，`writebackMd.js` 只做薄封装。

用法：python tests/unit/test_writeback_ui.py
"""
import io
import re
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "console" / "src"
PASS, FAIL = [], []

ALLOWED_TIERS = {12, 13, 15, 18}


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  → " + str(detail)[:260]) if detail else ""))


def scan_font_sizes(text):
    sizes = []
    for m in re.finditer(r"text-\[length:([0-9.]+)px\]", text):
        sizes.append(float(m.group(1)))
    for m in re.finditer(r"font-size:\s*([0-9.]+)px", text):
        sizes.append(float(m.group(1)))
    return sizes


def bad_tiers(text):
    sizes = [s for s in scan_font_sizes(text) if s != int(s) or int(s) not in ALLOWED_TIERS]
    return sorted(set(sizes))


def tiers(text):
    return sorted({int(s) for s in scan_font_sizes(text) if s == int(s)})


def main():
    wb = SRC / "WritebackPanel.vue"
    ed = SRC / "components" / "ui" / "UiEditor.vue"
    style = SRC / "style.css"
    discuss = SRC / "DiscussBookPanel.vue"
    help_panel = SRC / "HelpPanel.vue"
    wb_md = SRC / "writebackMd.js"

    check("WritebackPanel.vue 存在", wb.is_file())
    check("UiEditor.vue 存在（Ui* 基座新成员）", ed.is_file())
    if not (wb.is_file() and ed.is_file()):
        return finish()

    wtext = wb.read_text(encoding="utf-8")
    etext = ed.read_text(encoding="utf-8")

    print("\n【1】成品回写用上了共用编辑器 + 左右对照")
    check("WritebackPanel 引入并使用 UiEditor", "import UiEditor" in wtext
          and "<UiEditor" in wtext and "draftEditorRef" in wtext)
    check("草稿默认左右对照（split，不是只做预览/编辑两页签）",
          'const draftView = ref("split")' in wtext
          and '{ id: "split", label: "左右对照" }' in wtext, "")
    check("UiEditor 内核是原生 textarea（没有 contenteditable）",
          "<textarea" in etext and "contenteditable" not in etext.lower())
    check("UiEditor 有左右两栏 + 窄屏上下堆叠规则",
          "ui-editor-panes" in etext and ".ui-editor-panes" in style.read_text(encoding="utf-8")
          and "max-width: 1100px" in style.read_text(encoding="utf-8"))
    st_text = style.read_text(encoding="utf-8")
    app_text = (SRC / "App.vue").read_text(encoding="utf-8")
    ic_text = (SRC / "components" / "ui" / "UiIcon.vue").read_text(encoding="utf-8")
    check("UiIcon 是独立基座组件（currentColor 描边、无私有样式块）",
          "<svg" in ic_text and "currentColor" in ic_text and "<style" not in ic_text.lower())
    check("左导航可折叠（第三轮 B3=A：56px 图标轨 + 悬停名称）",
          "sidebarCollapsed" in app_text and "sidebar-toggle" in app_text
          and "side-rail" in app_text and "rail-tip" in app_text
          and "NAV_ICONS" in app_text and "navIcon" in app_text
          and "railLabel" in app_text and "rail-on" in app_text
          and "mofang_sidebar_collapsed" in app_text
          and "sidebar-reopen" not in app_text
          and "body.sidebar-collapsed #app" in st_text and "padding-left: 56px" in st_text
          and "body.sidebar-collapsed .side-rail" in st_text
          and ".rail-tip" in st_text and ".rail-item.rail-on" in st_text
          and "body.sidebar-collapsed .topbar { display: none; }" not in st_text)
    nav_layout = (SRC / "navLayout.js").read_text(encoding="utf-8")
    nav_ids = re.findall(r'\{ id: "([^"]+)", label:', nav_layout.split("export const NAV_ITEMS = [")[1].split("];")[0])
    icon_block = app_text.split("const NAV_ICONS = {")[1].split("};")[0] if "const NAV_ICONS = {" in app_text else ""
    missing_icons = [i for i in nav_ids if not re.search(r"\b" + re.escape(i) + r":\s*\"", icon_block)]
    check("左栏折叠态每个可见页签都有图标映射（NAV_ICONS 不缺项）", bool(nav_ids) and not missing_icons, missing_icons)
    check("审稿队列 / 只读库参考可折叠（返工：折叠后整栏移除，不留竖条）",
          "queueCollapsed" in wtext and "refCollapsed" in wtext
          and 'v-if="!queueCollapsed"' in wtext and 'v-if="!refCollapsed"' in wtext
          and "折叠审稿队列" in wtext and "折叠只读库参考" in wtext
          and "w-[44px]" not in wtext and "writing-mode:vertical-rl" not in wtext)
    check("折叠 / 展开按钮都是带边框 UiButton + UiIcon（不是无框 ghost / 文字字符）",
          all(re.search(r'<UiButton[^>]*variant="default"[^>]*aria-label="%s"' % lab, wtext, re.S)
              for lab in ("折叠审稿队列", "展开审稿队列", "折叠只读库参考", "展开只读库参考"))
          and "从窄条展开" not in wtext and ">»<" not in app_text and '"‹"' not in app_text
          and "sidebar-toggle hidden" in app_text and "rail-item h-[40px] w-[40px]" in app_text
          and "chevron-up" in ic_text and "chevron-down" in ic_text)
    check("右上角“收起”带向上箭头；关闭态“打开成品回写”带向下箭头",
          '<UiIcon name="chevron-up" />收起' in wtext
          and '<UiIcon name="chevron-down" />打开成品回写' in wtext)
    check("差异摘要整行可点（负边距铺满草稿区宽度）",
          "-mx-[16px] w-[calc(100%+32px)] justify-between px-[16px]" in wtext)
    check("侧栏折叠开关 38×38 带边框、与 logo 顶部对齐",
          'class="sidebar-toggle hidden h-[38px] w-[38px] px-[8px] min-[900px]:inline-flex"' in app_text
          and re.search(r'<UiButton[^>]*variant="default"[^>]*class="sidebar-toggle hidden h-\[38px\]', app_text, re.S)
          and ".sidebar-toggle { position: absolute; top: 18px; right: 12px; }" in st_text)
    check("Logo 字样下移 1.5px（不偏高）",
          all('y="21.5"' in (SRC / "assets" / f).read_text(encoding="utf-8")
              for f in ("logo-light.svg", "logo-dark.svg")))
    check("“更多”按钮与浮层已去掉；所有页签直接进滚动列表",
          'class="tab-group tab-more"' not in app_text
          and 'class="nav-more-pop"' not in app_text
          and "filter((id) => !(navLayout.value.hidden" not in app_text
          and "nav-more-group" not in app_text
          and ".topbar .tabs::-webkit-scrollbar" in st_text)
    nlp_text = (SRC / "NavLayoutPanel.vue").read_text(encoding="utf-8")
    check("导航布局面板只留组内排序（不再有预设/收起/放回）",
          'class="nl-preset"' not in nlp_text and 'class="nl-toggle"' not in nlp_text
          and "不再收进" in nlp_text)
    cat_text = (SRC / "showroom" / "blocks" / "CatalogBlock.vue").read_text(encoding="utf-8")
    check("滚动条样板件进控件目录（.scroll-slim）+ 侧栏用它",
          "scroll-slim" in cat_text and "滚动条" in cat_text
          and ".scroll-slim::-webkit-scrollbar" in st_text
          and "scrollbar-width: thin" not in st_text)
    check("WritebackPanel 没有裸 <button>（preflight 关闭时会直接落回浏览器默认灰底/边框）",
          "<button" not in wtext)
    check("基座边框 reset：零特异性 border-width=0 + 底边组件补零宽度（怪框框根因）",
          ":where(*, *::before, *::after)" in st_text and "border-width: 0;" in st_text
          and "border-x-0 border-t-0 border-b border-solid"
              in (SRC / "components" / "ui" / "UiTabs.vue").read_text(encoding="utf-8")
          and "border-x-0 border-t-0 border-b" in (SRC / "components" / "ui" / "UiDialog.vue").read_text(encoding="utf-8")
          and "border-x-0 border-t-0 border-b" in (SRC / "components" / "ui" / "UiTable.vue").read_text(encoding="utf-8"))
    empty_text = (SRC / "components" / "ui" / "UiEmptyState.vue").read_text(encoding="utf-8")
    tool_empty = empty_text.split('if (props.track === "tool") {')[1].split("}")[0]
    check("工具轨空态去掉虚线框 + 灰底（UiEmptyState 基座修）",
          "border" not in tool_empty and "bg-[var(--field-inset)]" not in tool_empty
          and "text-center" in tool_empty)
    check("顶栏压成一行（B2=A：删说明行与“第 3 步”行；状态行只在有消息时出现）",
          "第 3 步 · 三栏审稿" not in wtext
          and 'v-if="err || msg || releaseReceipt"' in wtext
          and "h-[calc(100vh-128px)]" in wtext and "max-h-[680px]" not in wtext
          and 'height="fill"' in wtext and "isFill" in etext)
    check("三栏合到单块白台面（不再三个圆角卡片；左右栏只有 1px 竖线）",
          'class="flex w-[240px] shrink-0 flex-col border-r border-solid border-[var(--border)]"' in wtext
          and 'class="flex w-[300px] shrink-0 flex-col gap-[8px] overflow-y-auto border-l border-solid border-[var(--border)] p-[12px]"' in wtext
          and "max-h-[680px]" not in wtext)
    check("步骤与视图切换是带边框按钮（U2 修订；UiEditor 不再用无框 UiTabs）",
          "mode === it.id ? 'on' : 'default'" in wtext
          and "view === t.id ? 'on' : 'default'" in etext and "UiTabs" not in etext)
    check("差异默认折叠成一行摘要、点开是可拖高抽屉（U3=A）",
          'const diffOpen = ref(false)' in wtext and 'aria-expanded' in wtext
          and "startDiffDrag" in wtext and "diffH" in wtext)
    check("编辑器按容器宽度堆叠（feedback #7）",
          "[data-ui-editor] { container-type: inline-size; }" in st_text
          and "@container (max-width: 560px)" in st_text)

    print("\n【2】字号四档 / 无硬编码颜色 / 无 window.confirm")
    check("WritebackPanel 实际字号档 = 4 档（12/13/15/18）",
          tiers(wtext) == [12, 13, 15, 18] and not bad_tiers(wtext),
          (tiers(wtext), bad_tiers(wtext)))
    check("UiEditor 字号档 ⊆ {12,13,15} 且无越界", set(tiers(etext)) <= {12, 13, 15}
          and not bad_tiers(etext), tiers(etext))
    check("WritebackPanel / UiEditor 没有裸 hex 颜色",
          not re.search(r"#[0-9a-fA-F]{3,8}\b", wtext) and not re.search(r"#[0-9a-fA-F]{3,8}\b", etext))
    check("没有 window.confirm（破坏性确认走应用内弹窗）",
          "window.confirm" not in wtext and "window.confirm" not in etext)
    check("UiEditor 不写 <style> 块（样式只走工具类 + 主题变量）",
          not re.search(r"<style[\s>]", etext.lower()))

    print("\n【3】可访问名 / e2e 钩子还在")
    for needle in ("data-writeback-panel", 'aria-label="审稿队列"', 'aria-label="草稿"',
                   'aria-label="库内参考"', 'aria-label="词条清单"',
                   'aria-label="条目详情"', 'aria-label="全选当前清单"',
                   'aria-label="批量档位"', 'aria-label="批量模板"',
                   "与现库词条的差异", "放行前不写任何草稿", "结构回检通过"):
        check("WritebackPanel 含 %s" % needle, needle in wtext)

    print("\n【4】Markdown 只留一套样式与一个解析核心")
    st = style.read_text(encoding="utf-8")
    check("style.css 有统一 .md-content", ".md-content {" in st)
    check("style.css 不再有 .wb-md / .md-body 旧类", ".wb-md" not in st and ".md-body" not in st)
    check("HelpPanel 用 md-content（不是旧 help-article 专属排版）",
          "md-content" in help_panel.read_text(encoding="utf-8"))
    check("DiscussBookPanel 不再自带 .md-body 样式块",
          ".md-body" not in discuss.read_text(encoding="utf-8"))
    check("writebackMd.js 只做薄封装（从 md.js 导入）",
          'from "./md.js"' in wb_md.read_text(encoding="utf-8"))

    print("\n反例（注入越界样本，判据必须认出来）")
    check("★ 反例：19px 被 bad_tiers 认出",
          bad_tiers("text-[length:19px]") == [19.0])
    check("★ 反例：5 档不能算四档",
          len(tiers("text-[length:12px] text-[length:13px] text-[length:14px] "
                    "text-[length:15px] text-[length:18px]")) == 5)
    check("★ 反例：裸 #fff 会被 hex 正则抓到",
          bool(re.search(r"#[0-9a-fA-F]{3,8}\b", "color: #fff")))
    return finish()


def finish():
    print("\n" + "=" * 60)
    print("成品回写界面判据：%d 通过 / %d 失败" % (len(PASS), len(FAIL)))
    if FAIL:
        print("失败项: " + "、".join(FAIL))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
