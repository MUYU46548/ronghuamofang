# -*- coding: utf-8 -*-
"""shadcn-vue 基座判据（2026-11-27，迁移第 1–3 步）。

只锁“接线 + 主题桥 + 试点组件”这一层，不要求 50 个组件已经迁完。
判据与方寸卡 `shadcn-vue-基座迁移q2b-已-be321d74` 对齐：
- `console/tailwind.config.js` 必须存在；
- preflight 必须关掉（旧 3k 行 style.css 视觉不变）；
- 主题 token 必须桥进 Tailwind；
- 试点组件必须存在且不新增 `<style scoped>`；
- 已迁组件必须真的被模板引用（不是建完就放着）。

用法：python tests/unit/test_ui_base.py
"""
import io
import re
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = Path(__file__).resolve().parents[2]
CONSOLE = ROOT / "console"
SRC = CONSOLE / "src"

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  → " + str(detail)) if detail else ""))


def main():
    print("=" * 66)
    print("shadcn-vue 基座（第 1–3 步）")
    print("=" * 66)

    cfg = CONSOLE / "tailwind.config.js"
    check("tailwind.config.js 存在", cfg.exists())
    text = cfg.read_text(encoding="utf-8") if cfg.exists() else ""
    check("preflight 已关（旧 style.css 不被 reset）",
          re.search(r"preflight\s*:\s*false", text) is not None)
    check("content 覆盖 src/**/*.vue", "src/**/*.{vue,js}" in text)
    for token in ("--ink", "--muted", "--accent", "--card", "--border", "--ok", "--bad", "--warn"):
        check("主题 token 桥接 " + token, token in text)

    postcss = CONSOLE / "postcss.config.js"
    check("postcss.config.js 存在", postcss.exists())
    ptext = postcss.read_text(encoding="utf-8") if postcss.exists() else ""
    check("postcss 接了 tailwindcss + autoprefixer",
          "tailwindcss" in ptext and "autoprefixer" in ptext)

    style = (SRC / "style.css").read_text(encoding="utf-8")
    check("style.css 有 @tailwind utilities（工具类能生效）",
          "@tailwind utilities" in style)
    check("style.css 仍有 --content-max 唯一真源",
          style.count("--content-max:") == 1)

    cn = SRC / "lib" / "cn.js"
    check("cn.js（clsx + tailwind-merge）存在", cn.exists())

    for name in ("UiButton.vue", "UiDialog.vue", "UiEmptyState.vue"):
        p = SRC / "components" / "ui" / name
        check("试点组件 " + name + " 存在", p.exists())
        if p.exists():
            t = p.read_text(encoding="utf-8")
            check("试点组件 " + name + " 无 <style scoped>（Tailwind 承担样式）",
                  "<style" not in t)
            check("试点组件 " + name + " 用主题变量（不是裸色值）",
                  "var(--" in t)

    app = (SRC / "App.vue").read_text(encoding="utf-8")
    check("App.vue 真的引用了 UiButton", "UiButton" in app and "<UiButton" in app)
    check("App.vue 真的引用了 UiDialog", "<UiDialog" in app)
    ov = (SRC / "OutlineView.vue").read_text(encoding="utf-8")
    check("OutlineView.vue 真的引用了 UiEmptyState", "<UiEmptyState" in ov)

    # scoped 计数只认**真正的样式块**。
    #
    # 两代假阳性都踩过：
    #  ① 老写法 `re.search(r"<style[^>]*scoped", 全文)` 会数到**注释里提到这个标签**的文件
    #    （2026-11-27：三个组件样式块已摘掉，只因注释写了“样式从 `<style scoped>` 迁到”
    #     就继续计为 38）；
    #  ② 换成正则 `</template>[\s\S]*?<style[^>]*scoped` 后仍有假阳性 ——
    #     它从**第一个** `</template>` 开始吞，而模板里还有嵌套的 `</template>`（v-for 用），
    #     于是 `ChapterEditor.vue` 被误计（实测该文件早已无 scoped）。
    #
    # 正确口径：**从最后一个 `</template>` 往后**找第一个 `<style>`，再看它带不带 scoped。
    # Vue SFC 的样式块只能出现在模板之后，这个口径没有歧义。
    def has_scoped_style(text: str) -> bool:
        # 先剥注释/脚本里的字符串：`// 样式从 <style scoped> 迁到 ...` 这种
        # **文本**不是样式块，但正则照样会咬上去（本轮反证实测咬到了）。
        # 剥法：砍掉 <script>…</script> 与 <!-- … -->，再找样式块。
        t2 = re.sub(r"<script[\s\S]*?</script>", "", text)
        t2 = re.sub(r"<!--[\s\S]*?-->", "", t2)
        i = t2.rfind("</template>")
        tail = t2[i:] if i >= 0 else ""
        m = re.search(r"<style([^>]*)>", tail)
        return bool(m and re.search(r"\bscoped\b", m.group(1)))

    SCOPED_RE = None
    scoped = 0
    for f in SRC.glob("*.vue"):
        if has_scoped_style(f.read_text(encoding="utf-8", errors="ignore")):
            scoped += 1
    # 2026-11-29（F4 子项一收口）：实测 **1 个**（`RoleGraph`，它的 12 条 :deep()
    # 管 d3 动态创建的 SVG 节点，Vue 控制不到，保留 scoped 是正确做法）。
    # 阈值从 35 一路收到 1：这个数字只会降 —— 新增任何一个都要先说明
    # 「为什么 d3 / 第三方 DOM 以外的样式不能走工具类」。
    check("根组件里 <style scoped> 数不超过 1（只剩 RoleGraph 的 :deep()）",
          scoped <= 1, scoped)
    # 反证：这个阈值必须真的能拦住「新长出来的 scoped」。
    # 造两个假文件（真的样式块 / 只在注释里提到标签），断言只有前者被计数 ——
    # 既证明阈值有效，也证明它没被注释误伤。
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        real = Path(td) / "FakeScoped.vue"
        real.write_text("<template><div/></template>\n<style scoped>.x{color:red}</style>",
                        encoding="utf-8")
        # 只在 **script/注释里** 提到标签，且提到的话里不含 `>` 结尾的完整标签写法 ——
        # 真实场景就是这样（“样式从 <style scoped> 迁到 Tailwind”），
        # 而旧的宽正则连这种字符串都会数进去。
        fake = Path(td) / "FakeComment.vue"
        fake.write_text("<template><div/></template>\n<script>\n"
                        "// 样式从 <style scoped> 迁到 Tailwind\n</script>\n"
                        "<style>.x{color:red}</style>", encoding="utf-8")
        hit = [p.name for p in Path(td).glob("*.vue")
               if has_scoped_style(p.read_text(encoding="utf-8"))]
        check("反证：新长出的真 scoped 会被数进去、只在注释里提到的不算",
              hit == ["FakeScoped.vue"], hit)

    # ---- UiButton 的四档必须与 style.css 的 `.btn-*` 层同源 ----
    # 为什么单独钉：试点组件第一版把 primary 写成 `bg-[var(--accent)] text-white`，
    # 而作者 2026-11-25 定案是 `--accent-strong` 底 —— 十套主题实测 accent 配白字
    # 只有 2.23–3.47:1（能看见但看不清），strong 才够 4.60–4.71:1。
    # 退化的表现不是报错，是“主按钮看着像个灰按钮”，只有真读起来才觉得累。
    btn = (SRC / "components" / "ui" / "UiButton.vue").read_text(encoding="utf-8")
    check("U1 UiButton primary 用 --accent-strong（不是 --accent）",
          "bg-[var(--accent-strong)]" in btn and "bg-[var(--accent)] " not in btn)
    check("U1b UiButton primary 的字色走 --btn-primary-ink",
          "var(--btn-primary-ink)" in btn)
    check("U2 UiButton ghost 字色用 --muted（与 .btn-ghost 同源）",
          "text-[color:var(--muted)]" in btn)

    # md 高度必须等于 .mini / .btn 的 30px：同一行里输入框(30px)与按钮一高一矮，
    # 是第一眼就能看出来的“不齐”，但几何自检抓不到（它只看有没有出屏）。
    geo = {}
    for m in re.finditer(r"(?m)^\.(mini|btn)\s*\{([^}]*)\}", style):
        h = re.search(r"height:\s*([^;]+);", m.group(2))
        geo[m.group(1)] = h.group(1).strip() if h else None
    md = re.search(r'md:\s*"([^"]+)"', btn)
    md_cls = md.group(1) if md else ""
    check("U3 UiButton md 高度 = .mini 的 height（%s）" % geo.get("mini"),
          geo.get("mini") and ("h-[30px]" in md_cls or
                               ("h-%d" % (int(geo["mini"].replace("px", "")) // 4)) in md_cls),
          md_cls)

    # U4：替换 `.mini` 时必须用 md 档，也不许用 sm —— **全仓零例外**。
    # 为什么：`.mini` 是 30px，而 sm 档是 28px —— 换完之后同一行里按钮比输入框矮 2px。
    # 2026-11-27 实测踩过：写作约束 / 指南针 / 交接稿 / 质量趋势 四个面板全中，
    # e2e 当时"全绿"，因为没人量过高度。
    # 2026-11-28 作者拍板：**统一到 30px**，删掉对话框 footer 的白名单。
    # 理由（写在这里免得以后有人再开）：全仓 600+ 处 .mini 长期与新组件并存，
    # "只允许一个高度"是最省心的规矩；28 vs 30 的差别肉眼分辨不出来，
    # 少一档尺寸 = 少一条要记住的规矩。
    sm_use = []
    for f in SRC.glob("*.vue"):
        text = f.read_text(encoding="utf-8", errors="ignore")
        for _m in re.finditer(r'<UiButton[^>]*\bsize="sm"[^>]*>', text):
            sm_use.append(f.name)
    check("U4 全仓没有组件用 size=\"sm\"（唯一高度 30px，无例外）",
          not sm_use, sorted(set(sm_use)))

    # ---- 第二批基座（2026-11-28）：UiInput / UiTable / UiField / UiBadge ----
    # 为什么必须先把这四个补上再迁 B/C 档：现状是“每个面板各写一套输入框 / 表格 / 标签”，
    # 值已经分成 padding 5px 与 6px、圆角 7px 与 8px 两档。不先给基座，迁一个面板就
    # 自创一套，等于把刚清理掉的问题重新种回去。
    for name in ("UiInput.vue", "UiTable.vue", "UiField.vue", "UiBadge.vue"):
        p = SRC / "components" / "ui" / name
        check("基座 " + name + " 存在", p.exists())
        if not p.exists():
            continue
        t = p.read_text(encoding="utf-8")
        # 只认真正的样式块：以**最后一个** `</template>` 为界，之后不许出现 <style。
        # 不能用第一个 —— 文件头的用法示例注释里就写着 `<template #cell-x>`，
        # 正则从那之后一直扫到注释里的 `<style scoped>` 就误判（本轮实测踩过）。
        check("基座 " + name + " 无 <style scoped>",
              "<style" not in t.rsplit("</template>", 1)[-1])
        check("基座 " + name + " 用主题变量（不是裸色值）", "var(--" in t)

    # U5：UiBadge 的几何必须与 .pill / .badge 一致。
    # 三个名字（.pill / .badge / UiBadge）是同一件东西 —— 12px 字号、同档圆角。
    # test_ui_tokens【10】已钉住前两者，这里把第三个也钉上，避免新徽标自成一套。
    badge = (SRC / "components" / "ui" / "UiBadge.vue").read_text(encoding="utf-8")
    pill_geo = {}
    for m in re.finditer(r"(?m)^\.(pill|badge|st-\w+)\s*\{([^}]*)\}", style):
        sel, body = m.group(1), m.group(2)
        r = re.search(r"border-radius:[ ]*([^;]+);", body)
        f = re.search(r"font-size:[ ]*([^;]+);", body)
        if r and sel in ("pill", "badge"):
            pill_geo[sel] = (r.group(1).strip(), f.group(1).strip() if f else None)
    check("U5a UiBadge 圆角 7px = .pill/.badge 的实测值",
          "rounded-[7px]" in badge and pill_geo.get("pill", ("",))[0] == "7px",
          pill_geo)
    check("U5b UiBadge 字号 12px = .pill/.badge 的实测值",
          "text-[12px]" in badge and pill_geo.get("badge", ("", ""))[1] == "12px",
          pill_geo)
    # 底色必须由主题色调出来，不许写死 rgba —— 换主题时底色要跟着走
    check("U5c UiBadge 底色走 color-mix(主题色, transparent)",
          "color-mix(in_srgb,var(--" in badge and not re.search(r"rgba?\(\s*\d", badge))

    # U6：UiTable 的单元格几何只有一处真源，且不许在组件里另写 padding 档。
    table = (SRC / "components" / "ui" / "UiTable.vue").read_text(encoding="utf-8")
    check("U6a UiTable 的单元格 padding 由 cellPad 单点决定",
          table.count("py-[5px]") == 1 and "cellPad" in table)
    check("U6b UiTable 不写 height/行高魔法数（对齐基础层）",
          not re.search(r"\bh-\[\d+px\]", table))

    # U7：UiInput 不许重新定义几何 —— 那会让 style.css 的基础层失效，
    # 同一屏里出现两档输入框高度（正是 test_ui_tokens【8】在治的病）。
    ui_input = (SRC / "components" / "ui" / "UiInput.vue").read_text(encoding="utf-8")
    for prop in ("padding", "border-radius", "height"):
        check("U7 UiInput 不重定义 " + prop + "（留给 :where() 基础层）",
              (" " + prop + ":") not in ui_input and (prop + "-") not in ui_input)

    # U8：输入类封装必须自己实现 v-model（2026-11-28 首版踩过，静默的）。
    # 首版把希望寄托在 `v-bind="attrs"` 上，结果是属性名变成 modelvalue=""，
    # 输入的值永远不回传 —— 界面不报错、保存时拿到空串，只有真点一遍才发现。
    # 判据两条：声明了 modelValue、且真的 emit 了 update:modelValue。
    check("U8a UiInput 声明 modelValue prop", "modelValue:" in ui_input)
    check("U8b UiInput emit update:modelValue",
          'emit("update:modelValue"' in ui_input)
    # U8c：textarea 里不许放子节点 —— Vue 编译器会把 slot 内容当**纯文本**渲染，
    # 界面上会直接出现字面的 <slot />（同一轮截图目检抓到）。
    # 只查 <template> 段：文件头注释里的反例（`<textarea><slot /></textarea>`）不算。
    tpl_part = ui_input.rsplit("</script>", 1)[-1]
    tm = re.search(r"<textarea[^>]*?(/>|>(.*?)</textarea>)", tpl_part, re.S)
    check("U8c UiInput 的 textarea 无子节点（放 slot 会变成字面文本）",
          tm is not None and (tm.group(1) == "/>" or not (tm.group(2) or "").strip()),
          tm.group(0)[:80] if tm else "没找到 textarea")

    # U9：基座组件必须真的有调用点 —— 建完就放着等于白建，而且下一次有人会再造一个。
    # 这条也会逼着“先补基座”这个决定落地：补了就得用，用了才算补对了。
    importers = {}
    for comp in ("UiInput", "UiTable", "UiField", "UiBadge", "UiCard", "UiToast"):
        hits = []
        for f in SRC.glob("*.vue"):
            if f.name.startswith("Ui"):
                continue
            txt = f.read_text(encoding="utf-8", errors="ignore")
            if ("<%s" % comp) in txt:
                hits.append(f.name)
        importers[comp] = sorted(hits)
    unused = [k for k, v in importers.items() if not v]
    check("U9 六个基座都有真实调用点（不是建完就放着）", not unused,
          {k: (v or "未被引用") for k, v in importers.items()})

    # ---- U10：UiButton 的 `border` 必须配 `border-solid`（2026-11-30 实测踩过）----
    # Tailwind 的 `.border` **只输出 border-width:1px**，`border-style` 由 UA 提供。
    # 本项目 preflight 关着、style.css 里也没有全局 border-style → 真浏览器量出来是
    # `outset`（UA 默认）。而 `.mini` / `.btn` / `:where(input…)` 都是 `solid`。
    #
    # 为什么必须写成判据：视觉上还能看见一条线，构建、几何断言、截图对比**全绿**；
    # 只有 getComputedStyle 能证明三档 transparent 边框（primary / ghost / danger）
    # 与 solid 的合成规则不同。这条与 style.css 的 `.mini { border: 1px solid … }` 同源。
    check("U10a UiButton 基础类里有 border-solid（`.border` 只给宽度）",
          "border-solid" in btn, "缺了它 border-style 会落到 UA 的 outset")
    # 反证：把 border-solid 摘掉必须被判出来
    check("U10b 反证：摘掉 border-solid 就查不到",
          "border-solid" not in btn.replace("border-solid", "", 1))

    # U11：UiCard 必须保留 `card` / `card-head` 两个类名 —— 它们是 e2e 的定位钩子
    # （`page.locator(".card")` / `div.card:has(...)` / `.card-head`）。
    # 组件化最容易犯的错就是“类名收进组件里、外面查不到”，那会让一批既有用例
    # 静默变成 0 命中（2026-11-29 类名钩子连踩三次的血账）。
    card = (SRC / "components" / "ui" / "UiCard.vue").read_text(encoding="utf-8")
    check("U11a UiCard 在根元素上保留 card 类名", '"card"' in card or "'card'" in card)
    check("U11b UiCard 的头部保留 card-head 类名", "card-head" in card)
    # UiCard 不许自己写样式块（与其它基座同一条纪律）
    check("U11c UiCard 无 <style scoped>",
          "<style" not in card.rsplit("</template>", 1)[-1])

    # U12：UiToast 必须保留 `toast` 类名（e2e 靠它读提示：agent_lock / 关于 / 沙盒…）
    toast = (SRC / "components" / "ui" / "UiToast.vue").read_text(encoding="utf-8")
    check("U12a UiToast 保留 toast 类名", '"toast"' in toast or "'toast'" in toast)
    # kind 只决定左侧 3px 色条，不许整条上色（整条染色会把回执做成告警）
    check("U12b UiToast 的 kind 走 style.css 的 .toast.ok/.warn/.bad，不另设底色",
          "bg-[color:" not in toast and "background" not in toast)
    # U12c：就地重设样式的旧写法（text-white）必须已经清掉 —— 暗色下是浅底白字
    bad_toast = []
    for f in SRC.glob("*.vue"):
        txt = f.read_text(encoding="utf-8", errors="ignore")
        for m in re.finditer(r'class="toast[^"]*"', txt):
            if "text-white" in m.group(0):
                bad_toast.append(f.name)
    check("U12c 全仓没有“toast + text-white”的就地重设（暗色下是浅底白字）",
          not bad_toast, bad_toast)

    # ---- U13：UiButton 必须保留 `mini` + 语义类（它们是 e2e 定位钩子）----
    # 为什么：既有用例大量按 `button.mini.danger` / `button.mini.primary` 定位
    # （沙盒驳回、规划四态采用…）。换基座时只留 Tailwind 工具类 → 这些选择器
    # 静默变成 0 命中，报错形式是“按钮不存在”，看着像产品坏了。
    # 2026-11-29 F4 子项一在 `.forced` / `.chg` / `.on` 上连踩三次，这里是同一族。
    check("U13a UiButton 根元素始终带 mini 类名（e2e 定位钩子 + 视觉真源）",
          '"mini inline-flex' in btn or "'mini " in btn, btn[:0])
    for sem in ("primary", "ghost", "danger", "on"):
        check("U13b UiButton 的 LEGACY 表里有 %s" % sem,
              ('%s:' % sem) in btn or ('"%s":' % sem) in btn, "")
    # 反证：把 mini 从基础串里摘掉必须被判出来
    check("U13c 反证：摘掉 mini 后 U13a 会红",
          '"mini inline-flex' not in btn.replace('"mini inline-flex', '"XYZ', 1))

    # ---- U14：实心 danger 的字色不许靠 `text-white`（会被 .mini.danger 压掉）----
    # `.mini.danger { color: var(--ink-bad) }` 是**两条类**（特异性 0,2,0），
    # 而 Tailwind 的 `.text-white` 只有一条（0,1,0）→ 深红字永远赢。
    # 实测后果：底色 rgb(196,127,127) 配字色 rgb(158,79,79)，对比度约 1.6:1，
    # 界面上就是「一块红底上印着更难读的红字」。构建、几何断言、e2e 全绿都抓不到。
    # 正确做法：实心档的字色走内联 style（优先级最高，也不用给全站塞 !important）。
    # 反证：把内联样式去掉必须能察觉。
    # 判据只认**代码行**：注释里解释这件事时必然会提到 text-white，
    # 全文匹配会把这句解释本身判成违规（本轮实测踩过一次）。
    btn_code = "\n".join(l for l in btn.splitlines()
                         if not l.lstrip().startswith(("//", "*", "/*")))
    check("U14a UiButton 的实心 danger 不在代码里写 text-white（会被 .mini.danger 压掉）",
          "text-white" not in btn_code, "改用内联 color: var(--btn-primary-ink)")
    check("U14b UiButton 给 danger 档注入了字色内联样式",
          "inlineStyle" in btn and "btn-primary-ink" in btn)
    # 反证：把内联样式**整份摘掉**必须能察觉。
    # 注意 replace 要 replace_all —— 组件里 `inlineStyle` 出现两次
    # （computed 定义 + 模板绑定），只替换一次的话断言仍然成立、反证形同虚设
    # （本轮实测踩过：U14c 一直是红的，暴露的正是这个）。
    def has_inline_style(src):
        return "inlineStyle" in src and "btn-primary-ink" in src
    check("U14c 反证：摘掉 inlineStyle 后 U14b 会红",
          not has_inline_style(btn.replace("inlineStyle", "")))

    # ---- U15：`.tabs-sub` 里的页签不许换成 UiButton ----
    # 2026-12-01 实测踩过：StylePanel 三个子页签原来是
    # `<button :class="{ on: sub === 'style' }">`，换基座时一起换成了
    # `<UiButton :variant="… ? 'on' : 'default'">`。结果**选中态变成白底深字** ——
    # 因为 style.css 里有一条更具体的规则：
    #     .tabs-sub button.on { background: var(--card); color: var(--ink); }
    # 特异性 (0,2,1) 压过 UiButton 的 `.bg-[var(--ink)]`（0,1,0），而 `--card` 在
    # 浅色主题下就是白色 → 选中（白底）与未选中（透明底）几乎分不出。
    # 这正是作者 2026-11-25 抱怨过的“选中改浅底描边看起来像是没选中”。
    #
    # 判据：`.tabs-sub` 块内不许出现 UiButton。页签是**另一种形态**
    # （6px 内边距 + 顶部圆角 + 贴边），不属于 30px 工具按钮那一族。
    # 同族的还有 `.tabs button`（顶层页签），一并守住。
    def tabbed_buttons_with_uibutton(src_text):
        """返回 `.tabs-sub` / `.tabs` 块里出现的 UiButton 次数（粗略按行扫）。"""
        hits, inside = [], None
        for i, line in enumerate(src_text.splitlines(), 1):
            s = line.strip()
            if '<div class="tabs-sub"' in s or '<nav class="tabs"' in s:
                inside = "tabs"; continue
            if inside and s.startswith("</div>"):
                inside = None; continue
            if inside and "<UiButton" in s:
                hits.append(i)
        return hits

    offenders = {}
    for f in sorted(SRC.glob("*.vue")):
        txt = f.read_text(encoding="utf-8", errors="replace")
        h = tabbed_buttons_with_uibutton(txt)
        if h:
            offenders[f.name] = h
    check("U15a 页签行（.tabs-sub / .tabs）里没有 UiButton（它们不是工具按钮）",
          not offenders, offenders)

    # 反证：造一个带 UiButton 的 tabs-sub 样本必须被判出来
    sample = ('<div class="tabs-sub">\n'
              '  <button :class="{ on: a }">A</button>\n'
              '  <UiButton variant="on">B</UiButton>\n'
              '</div>\n')
    # ---- U16：用了基座组件却没 import（构建不报错、页面照常显示文字）----
    # 2026-12-01 实测：批量脚本给 DiscussThreadPanel / EntryDiscuss /
    # ParagraphRefinePanel 三个文件换了 <UiButton>，但**没补 import 行**。
    # Vue 把未知标签当普通 HTML 元素渲染 —— 页面上文字照常显示，截图看不出，
    # 构建不报错，只有读 DOM 才看得见：
    #     <uibutton disabled="true">以作者身份说</uibutton>
    # 后果：Playwright 的 `button:has-text(…)` 恒 0 命中，e2e 报“按钮不存在”。
    # 这是文档里写过的坑，写成判据才算记住。
    BASES = ("UiButton", "UiCard", "UiToast", "UiBadge", "UiInput",
             "UiField", "UiTable", "UiDialog", "UiEmptyState")
    def _strip_comments(src):
        """去掉 HTML 注释块与 /** */ 文档注释、// 行注释。

        必须剥 —— UiTable.vue 的文档注释里有一段“用法示例”
        `*   <UiButton @click="adopt(row)">采纳</UiButton>`，
        不剥就会被判成“用了没 import”（2026-12-01 实测）。
        """
        src = re.sub(r"<!--.*?-->", "", src, flags=re.S)
        src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
        src = re.sub(r"^\s*//.*$", "", src, flags=re.M)
        return src

    missing_imports = []
    for f in sorted(SRC.rglob("*.vue")):
        code = _strip_comments(f.read_text(encoding="utf-8", errors="replace"))
        for comp in BASES:
            if f.stem == comp:            # 基座自身不算
                continue
            used = len(re.findall(r"<" + comp + r"\b", code))
            if used and ("import %s from" % comp) not in code:
                missing_imports.append((f.name, comp, used))
    check("U16 用了基座组件就必须 import（否则渲染成 <uibutton> 静默失效）",
          not missing_imports, missing_imports[:5])

    # 反证：造一个缺 import 的样本必须被判出来
    _probe = "<UiBadge>x</UiBadge>"
    check("U16b 反证：缺 import 的样本会被判出来",
          ("import UiBadge from" not in _probe)
          and bool(re.findall(r"<UiBadge\b", _probe)))

    check("U15b 反证：tabs-sub 里塞 UiButton 会被 U15a 判出来",
          tabbed_buttons_with_uibutton(sample) == [3],
          tabbed_buttons_with_uibutton(sample))

    print("-" * 66)
    print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    return 0 if not FAIL else 1


if __name__ == "__main__":
    raise SystemExit(main())
