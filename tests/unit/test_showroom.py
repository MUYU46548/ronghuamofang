# -*- coding: utf-8 -*-
"""界面样板房（showroom）静态判据（2026-12-27）。

锁定：
- `console/src/showroom/` 六块 + README 存在，每块顶部九字段文件头齐全；
- 只在开发模式挂载（main.js 的 DEV 守卫），旧 App / 打包产物里没有样板房；
- 主题清单与 App.vue 的 10 套一致；每套主题补了纸墨令牌且对比度达标；
- 不写裸色值（hex）、不写直角引号；字号 / 间距只在约定档内；
- 每个块用到的 `Ui*` 都有 import，`UiTabs` 存在且无 `<style scoped>`。

真浏览器里的对比度 / 焦点 / 可点区 / 空态由 `tests/e2e/e2e_showroom.py` 跑。
用法：python tests/unit/test_showroom.py
"""
import io
import re
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "console" / "src"
SHOWROOM = SRC / "showroom"
UI = SRC / "components" / "ui"

PASS, FAIL = [], []

BLOCKS = {
    "catalog": "CatalogBlock.vue",
    "editor": "EditorBlock.vue",
    "review": "ReviewBlock.vue",
    "ledger": "LedgerBlock.vue",
    "run": "RunBlock.vue",
    "settings": "SettingsBlock.vue",
}
HEADER_FIELDS = [
    "用途：", "何时照抄：", "必用：", "尺寸与间距：", "能放：",
    "不能放：", "禁改：", "可换：", "参照真页：",
]


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  -> " + str(detail)[:260]) if detail else ""))


def _strip_comments(text: str) -> str:
    return re.sub(r"/\*.*?\*/", "", re.sub(r"<!--.*?-->", "", text, flags=re.S), flags=re.S)


def case_files_and_headers():
    print("\n【1】六块 + README + 九字段文件头")
    check("showroom 目录存在", SHOWROOM.is_dir())
    check("README.md 存在", (SHOWROOM / "README.md").exists())
    readme = (SHOWROOM / "README.md").read_text(encoding="utf-8") if (SHOWROOM / "README.md").exists() else ""
    for bid, fname in BLOCKS.items():
        p = SHOWROOM / "blocks" / fname
        check("块 %s 存在（%s）" % (bid, fname), p.exists())
        if not p.exists():
            continue
        text = p.read_text(encoding="utf-8")
        head = text[:3000]
        missing = [f for f in HEADER_FIELDS if f not in head]
        check("块 %s 文件头九字段齐全" % bid, not missing, missing)
        check("块 %s 根元素挂 data-showroom-block=%s" % (bid, bid),
              ('data-showroom-block="%s"' % bid) in text)
        check("块 %s 在 README 地址表里" % bid, ("#/showroom/%s" % bid) in readme)
    check("README 写清 #/showroom 默认入口", "#/showroom" in readme and "CatalogBlock.vue" in readme)


def case_dev_only():
    print("\n【2】只在开发模式挂载；旧 App 与打包产物不引用")
    main = (SRC / "main.js").read_text(encoding="utf-8")
    app = (SRC / "App.vue").read_text(encoding="utf-8")
    check("main.js 有 import.meta.env.DEV 守卫", "import.meta.env.DEV" in main)
    check("main.js 动态引入 showroom/mountShowroom.js", "./showroom/mountShowroom.js" in main)
    check("main.js 顶部没有静态 import showroom",
          not re.search(r'(?m)^import .*showroom', main))
    check("App.vue 没有引用 showroom", "showroom" not in app.lower())
    check("mountShowroom.js 存在", (SHOWROOM / "mountShowroom.js").exists())
    dist = ROOT / "console" / "renderer" / "dist"
    if dist.exists():
        hits = []
        for f in dist.rglob("*"):
            if f.is_file() and f.suffix.lower() in (".js", ".css", ".html", ".json"):
                try:
                    t = f.read_text(encoding="utf-8", errors="ignore")
                except OSError:
                    continue
                if "showroom" in t.lower() or "界面样板房" in t:
                    hits.append(f.name)
        check("打包产物里没有 showroom 入口 / 分包 / 路由字符串", not hits, hits[:6])
    else:
        check("打包产物检查（dist 不存在 -> 未执行，不算通过）", False, "先 npm run build")


def case_themes_and_tokens():
    print("\n【3】10 套主题一致；纸墨令牌齐全且对比度 ≥ 4.5")
    app = (SRC / "App.vue").read_text(encoding="utf-8")
    themes_js = (SHOWROOM / "themes.js").read_text(encoding="utf-8")
    m_app = re.search(r"const THEMES\s*=\s*\[(.*?)\];", app, re.S)
    m_sr = re.search(r"export const THEMES\s*=\s*\[(.*?)\];", themes_js, re.S)
    app_ids = re.findall(r'\{\s*id:\s*"([a-z-]+)",\s*name:', m_app.group(1)) if m_app else []
    sr_ids = re.findall(r'\{\s*id:\s*"([a-z-]+)",\s*name:', m_sr.group(1)) if m_sr else []
    check("themes.js 的 10 套主题与 App.vue 逐项一致", app_ids == sr_ids, (app_ids, sr_ids))
    m = re.search(r"const DARK_THEMES\s*=\s*\[(.*?)\];", app, re.S)
    app_dark = re.findall(r'"([a-z-]+)"', m.group(1)) if m else []
    m2 = re.search(r"export const DARK_THEMES\s*=\s*\[(.*?)\];", themes_js, re.S)
    sr_dark = re.findall(r'"([a-z-]+)"', m2.group(1)) if m2 else []
    check("暗色主题清单一致", app_dark == sr_dark, (app_dark, sr_dark))

    css = _strip_comments((SRC / "style.css").read_text(encoding="utf-8"))
    blocks = {}
    for m3 in re.finditer(r"([^{}]*)\{([^{}]*)\}", css):
        sel, body = m3.group(1), m3.group(2)
        ids = re.findall(r"theme-([\w-]+)", sel)
        if not ids:
            continue
        vars_ = dict(re.findall(r"(--[\w-]+)\s*:\s*([^;]+);", body))
        for i in ids:
            blocks.setdefault(i, {}).update(vars_)
    need = ["--paper", "--paper-ink", "--paper-muted", "--paper-rule", "--paper-wash", "--paper-seal"]
    missing = {}
    for tid in sr_ids:
        miss = [v for v in need if not re.search(r"#[0-9a-fA-F]{6}", blocks.get(tid, {}).get(v, ""))]
        if miss:
            missing[tid] = miss
    check("每套主题都定义了 6 个纸墨令牌（字面色值）", not missing, missing)

    def lin(c):
        c = c / 255.0
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    def lum(h):
        h = h.lstrip("#")
        r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
        return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)

    def contrast(a, b):
        la, lb = lum(a), lum(b)
        return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)

    bad = []
    for tid in sr_ids:
        b = blocks.get(tid, {})
        for fg, bg in (("--paper-ink", "--paper"), ("--paper-muted", "--paper"),
                       ("--paper-seal", "--paper"), ("--paper-ink", "--paper-wash"),
                       ("--paper-muted", "--paper-wash")):
            a, c = b.get(fg, ""), b.get(bg, "")
            if not re.search(r"#[0-9a-fA-F]{6}$", a) or not re.search(r"#[0-9a-fA-F]{6}$", c):
                bad.append("%s %s/%s 未解析" % (tid, fg, bg))
                continue
            r = contrast(a.strip(), c.strip())
            if r < 4.5:
                bad.append("%s %s/%s=%.2f" % (tid, fg, bg, r))
    check("纸墨令牌对比度全部 ≥ 4.5:1（10 套 × 5 对）", not bad, bad[:5])
    check("--font-serif 已定义", "--font-serif:" in css)
    check("--scrim 已定义", "--scrim:" in css)
    check("主题数仍是 10（没有新增）", len(sr_ids) == 10, sr_ids)


def case_static_rules():
    print("\n【4】颜色 / 字号 / 间距 / 标点的静态门")
    files = []
    for p in SHOWROOM.rglob("*"):
        if p.is_file() and p.suffix.lower() in (".vue", ".js", ".css", ".md"):
            files.append(p)
    check("收集到 showroom 源文件", len(files) >= 9, len(files))
    hex_bad = []
    quote_bad = []
    for f in files:
        if f.suffix.lower() == ".md":
            continue
        code = _strip_comments(f.read_text(encoding="utf-8"))
        for no, line in enumerate(code.splitlines(), 1):
            if re.search(r"#[0-9a-fA-F]{3,8}\b", line):
                hex_bad.append("%s:%d" % (f.name, no))
            if re.search(r"var\(--[^)]*,\s*#", line):
                hex_bad.append("%s:%d(fallback)" % (f.name, no))
        raw = f.read_text(encoding="utf-8")
        if any(c in raw for c in "\u300c\u300d\u300e\u300f"):
            quote_bad.append(f.name)
    check("showroom 源文件没有硬编码 hex", not hex_bad, hex_bad[:6])
    check("showroom 源文件没有直角引号", not quote_bad, quote_bad)

    allowed_sizes = {"12", "13", "15", "18"}
    size_bad, sp_bad = [], []
    for f in files:
        if f.suffix.lower() != ".vue":
            continue
        text = f.read_text(encoding="utf-8")
        for m in re.finditer(r"text-\[(?:length:)?(\d+(?:\.\d+)?)px\]", text):
            if m.group(1) not in allowed_sizes:
                size_bad.append("%s:%s" % (f.name, m.group(1)))
        for m in re.finditer(r"(?<![\w-])(?:p|px|py|pt|pb|pl|pr|m|mx|my|mt|mb|ml|mr|gap|gap-x|gap-y)-\[(\d+)px\]", text):
            v = int(m.group(1))
            if v % 4 != 0:
                sp_bad.append("%s:%s" % (f.name, m.group(0)))
    check("showroom 字号只在 12 / 13 / 15 / 18 四档", not size_bad, size_bad[:6])
    check("showroom 显式间距都是 4 的倍数", not sp_bad, sp_bad[:8])


def case_ui_base():
    print("\n【5】基座新变体与新成员")
    tabs = UI / "UiTabs.vue"
    check("UiTabs.vue 存在", tabs.exists())
    if tabs.exists():
        t = tabs.read_text(encoding="utf-8")
        check("UiTabs 无 <style scoped>", "<style" not in t.rsplit("</template>", 1)[-1])
        check("UiTabs 用主题变量", "var(--" in t)
        check("UiTabs 两轨都有（tool / paper）", '"paper"' in t and '"tool"' in t)
        check("UiTabs 支持 v-model", "modelValue" in t and "update:modelValue" in t)
    for name, prop, tracks in (("UiButton", 'track', ("tool", "paper")),
                               ("UiCard", 'variant', ("tool", "paper")),
                               ("UiInput", 'variant', ("tool", "paper")),
                               ("UiBadge", 'track', ("tool", "paper")),
                               ("UiTable", 'variant', ("tool",)),
                               ("UiField", 'track', ("tool", "paper")),
                               ("UiEmptyState", 'track', ("tool", "paper")),
                               ("UiDialog", 'variant', ("tool", "paper"))):
        p = UI / (name + ".vue")
        t = p.read_text(encoding="utf-8") if p.exists() else ""
        check("%s 加了双轨入口 %s（%s）" % (name, prop, "/".join(tracks)),
              (prop + ":") in t and all(tr in t for tr in tracks))
    # 用了 Ui* 就必须 import（含 UiTabs —— test_ui_base 的 BASES 尚未登记它）
    bases = ("UiButton", "UiBadge", "UiCard", "UiDialog", "UiEmptyState", "UiField",
             "UiInput", "UiTable", "UiTabs")
    missing = []
    for f in SHOWROOM.rglob("*.vue"):
        code = _strip_comments(f.read_text(encoding="utf-8"))
        for comp in bases:
            if f.stem == comp:
                continue
            if re.search(r"<" + comp + r"\b", code) and ("import %s from" % comp) not in code:
                missing.append((f.name, comp))
    check("showroom 用到的 Ui* 全部有 import", not missing, missing[:6])
    for f in SHOWROOM.rglob("*.vue"):
        t = f.read_text(encoding="utf-8")
        if "<style" in t.rsplit("</template>", 1)[-1]:
            check("showroom " + f.name + " 不写 <style>", False)
    check("showroom 所有块都不写 <style>", True)


def main():
    print("=" * 66)
    print("界面样板房静态判据（showroom）")
    print("=" * 66)
    case_files_and_headers()
    case_dev_only()
    case_themes_and_tokens()
    case_static_rules()
    case_ui_base()
    print("\n" + "=" * 66)
    print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    for f in FAIL:
        print("  ✗ " + f)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    raise SystemExit(main())
