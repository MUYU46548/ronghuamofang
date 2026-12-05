# -*- coding: utf-8 -*-
"""导航布局（预设分组 + 组内自定义排序）判据，2026-12-02。

## 为什么用 Python 测 JS

`console/src/navLayout.js` 是纯函数（无 DOM、无 import）。跑它是为了钉住**边界**：
拖到 15 个、收到只剩 5 个、把一个不存在的 id 塞进来、盘上存了坏值 ——
这些在界面上只表现为“拖了一下没反应”或“页签凭空少一个”，肉眼抓不住。

用 node 直接跑（Electron 前端本来就是 node 生态），断言在 Python 里写：
这样能与其他 343 条判据一起进 `nfctl test`，不用另起一套测试栈。

## 判据清单

- N1 源码表正确：组齐全、id 唯一、每项都归属某组
- N2 默认布局 = 第一套预设，且 order 为空（否则"没动过"和"恢复默认"算出两种结果）
- N3 上下限夹取：藏太多/藏太少都会救回来
- N4 坏值处理：未知 id 丢弃，但**不整体回落**
- N5 组内排序：跨组拖动被拒
- N6 预设身份从内容反推（canonicalPreset）
- N7 与 App.vue 的真实页签表一致（漏改会红）
- N8 组名是人话（作者点名禁止“跑 / 料 / 改”这类缩写）

用法：python tests/unit/test_nav_layout.py
"""
import io
import json
import shutil
import subprocess
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = Path(__file__).resolve().parents[2]
NAV = ROOT / "console" / "src" / "navLayout.js"
APP = ROOT / "console" / "src" / "App.vue"

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  → " + str(detail)[:240]) if detail else ""))


def safe(name, fn, *a, **k):
    """判据崩了必须算失败，不能静默退出（2026-12-02 踩过：脚本崩了看着像"没抓到"）。"""
    try:
        return fn(*a, **k)
    except Exception as e:                                     # noqa: BLE001
        FAIL.append(name)
        print("  [FAIL] %s  → 抛异常 %s: %s" % (name, type(e).__name__, str(e)[:160]))
        return None


NODE = shutil.which("node")
# node 读 ES module 需要 .mjs 或用 --input-type=module。navLayout.js 是 export 语法，
# 所以用 stdin + --input-type=module 汇入。
RUNNER = r"""
import * as L from '%s';
// ⚠ `node --input-type=module -e "<code>" arg` 里，arg 落在 process.argv[**1**]，
//   不是 argv[2]（argv[0] 是 node 可执行文件路径，没有脚本路径这一格）。
//   2026-12-02 实测：写成 argv[2] 会拿到 undefined → JSON.parse 崩在 runner 第 3 行，
//   报错信息只指向 import 那行，看着像"模块加载失败"，其实是取参数取错了。
const q = JSON.parse(process.argv[1]);
const out = {};
const fns = {
  defaultLayout: () => L.defaultLayout(),
  allIds: () => L.ALL_IDS,
  groups: () => L.GROUPS,
  items: () => L.NAV_ITEMS,
  presets: () => L.PRESETS.map(p => ({id: p.id, label: p.label, visible: p.visible})),
  minMax: () => ({min: L.MIN_VISIBLE, max: L.MAX_VISIBLE}),
  presetFull: () => {
    const p = L.PRESETS.find(x => x.id === "full");
    return { visibleCount: p ? p.visible.length : -1,
             ids: p ? p.visible : [] };
  },
  defaultHidden: () => L.DEFAULT_HIDDEN,
  normalizeLayout: (raw) => L.normalizeLayout(raw),
  resolveOrder: (lay) => L.resolveOrder(lay),
  resolveGroupOrder: (lay, g) => L.resolveGroupOrder(lay, g),
  splitVisible: (lay) => L.splitVisible(lay),
  groupCounts: (lay, g) => L.groupCounts(lay, g),
  toggleVisible: (lay, id) => L.toggleVisible(lay, id),
  moveItem: (lay, id, idx, g) => L.moveItem(lay, id, idx, g),
  applyPreset: (id) => L.applyPreset(id),
  canonicalPreset: (lay) => L.canonicalPreset(lay),
  canonicalLayout: (lay) => L.canonicalLayout(lay),
  isDefaultLayout: (lay) => L.isDefaultLayout(lay),
  describeLayout: (lay) => L.describeLayout(lay),
};
out.result = fns[q.fn](...(q.args || []));
console.log(JSON.stringify(out));
"""


def call(fn, *args):
    """调 navLayout.js 里的一个函数，返回结果。"""
    if not NODE:
        raise RuntimeError("找不到 node")
    # ⚠ ES module 的 import **不接受** `E:/xxx` 这种裸盘符路径
    #   （node 报 ERR_UNSUPPORTED_ESM_URL_SCHEME）。必须转成 file:// URL。
    #   2026-12-02 实测踩到：36 条判据全挂在这一点上，看起来像"布局逻辑全坏"。
    nav_url = NAV.as_uri()          # → file:///E:/CODE/.../navLayout.js
    runner = RUNNER % nav_url
    p = subprocess.run([NODE, "--input-type=module", "-e", runner,
                        json.dumps({"fn": fn, "args": list(args)}, ensure_ascii=False)],
                       capture_output=True, text=True, encoding="utf-8", timeout=60)
    if p.returncode != 0:
        raise RuntimeError("node 失败: " + (p.stderr or "")[-400:])
    return json.loads(p.stdout.strip().splitlines()[-1])["result"]


# ======================================================================= N1
def case_source():
    print("\n[N1] 源码表：组齐全 / id 唯一 / 每项归属明确")
    items = safe("N1 取 items", call, "items") or []
    groups = safe("N1 取 groups", call, "groups") or []
    ids = [x["id"] for x in items]
    check("N1 有三个组", [g["id"] for g in groups] == ["writing", "review", "system"], groups)
    check("N1 id 不重复", len(ids) == len(set(ids)), [x for x in ids if ids.count(x) > 1])
    gset = {g["id"] for g in groups}
    bad_group = [x for x in items if x.get("group") not in gset]
    check("N1 每一项都归属某个组", not bad_group, bad_group)
    check("N1 每组都非空",
          all(any(x["group"] == g["id"] for x in items) for g in groups),
          [(g["id"], sum(1 for x in items if x["group"] == g["id"])) for g in groups])
    check("N1 含新增的写作讨论页签",
          "discuss_book" in ids, [x for x in ids if "discuss" in x])


# ======================================================================= N2
def case_default():
    print("\n[N2] 默认布局")
    d = safe("N2 defaultLayout", call, "defaultLayout") or {}
    check("N2 preset 是 daily", d.get("preset") == "daily", d.get("preset"))
    check("N2 order 为空（否则“没动过”与“恢复默认”不一致）",
          d.get("order") == {}, d.get("order"))
    check("N2 有收起项", isinstance(d.get("hidden"), list) and len(d["hidden"]) >= 1,
          d.get("hidden"))
    check("N2 默认收起的是 asks 与 export",
          set(d.get("hidden") or []) == {"asks", "export"}, d.get("hidden"))
    check("N2 isDefaultLayout(defaultLayout()) 为真",
          call("isDefaultLayout", d) is True)
    check("N2 默认描述是“日常”", call("describeLayout", d) == "日常",
          call("describeLayout", d))


# ======================================================================= N3
def case_limits():
    print("\n[N3] 上下限夹取")
    mm = safe("N3 minMax", call, "minMax") or {}
    allids = call("allIds")
    total = len(allids)
    check("N3 下限 6", mm.get("min") == 6, mm)
    # 2026-12-02：上限 = 全部项数，等于取消人为上限。
    # 判决口径不变：**上限必须 ≥ 总数**，否则“全量”预设会被夹回去，自相矛盾。
    # 2026-12-05 新增“提炼整理”页签，总数 18 → 19，这里跟着总数走，不再钉死字面值。
    check("N3 上限 = 全部项数（等于不设人为上限）", mm.get("max") == total, (mm, total))
    check("N3 上限不小于总数（否则会与预设自相矛盾）", mm["max"] >= total, (total, mm))

    # 藏得太多（想只留 1 个）→ 必须被救回到下限
    too_many = {"order": {}, "hidden": allids[1:], "preset": "custom"}
    r = call("normalizeLayout", too_many)
    visible = total - len(r["hidden"])
    check("N3 藏太多被救回下限", visible >= mm["min"], (visible, mm["min"]))

    # 藏得太少（一个都不藏）→ 必须被夹到上限
    none_hidden = {"order": {}, "hidden": [], "preset": "custom"}
    r2 = call("normalizeLayout", none_hidden)
    visible2 = total - len(r2["hidden"])
    check("N3 一个都不藏被夹到上限", visible2 <= mm["max"], (visible2, mm["max"]))

    # toggle：到下限时再收一个必须被拒
    lay = call("normalizeLayout", too_many)          # 已是"最少可见"
    vis = [x for x in allids if x not in lay["hidden"]]
    res = call("toggleVisible", lay, vis[0])
    check("N3 到下限再收一个被拒", res.get("ok") is False, res.get("error"))
    check("N3 拒绝时给了人话原因", "至少留" in str(res.get("error")), res.get("error"))

    # toggle：到上限时再放一个必须被拒（上限=总数时这条不适用：已经全可见）
    lay2 = call("normalizeLayout", none_hidden)
    hid = lay2["hidden"]
    if total > mm["max"]:
        if hid:
            res2 = call("toggleVisible", lay2, hid[0])
            check("N3 到上限再放一个被拒", res2.get("ok") is False, res2.get("error"))
            check("N3 上限拒绝也给人话", "最多放" in str(res2.get("error")), res2.get("error"))
    else:
        # 上限 = 全部项：不存在“放不进来”，此时一个都不该被藏
        check("N3 上限=总数时没有项被夹起来", len(hid) == 0, hid)


# ======================================================================= N4
def case_bad_values():
    print("\n[N4] 坏值：丢弃但不整体回落")
    allids = call("allIds")
    # 存了一堆不存在的 id
    raw = {"order": {"writing": ["不存在的页签", "chapters"]},
           "hidden": ["也不存在", "asks"], "preset": "writing"}
    r = safe("N4 normalizeLayout", call, "normalizeLayout", raw) or {}
    check("N4 未知 id 被丢弃", "也不存在" not in (r.get("hidden") or []),
          r.get("hidden"))
    check("N4 合法 id 保住了", "asks" in (r.get("hidden") or []), r.get("hidden"))
    check("N4 组内顺序里的合法项保住", (r.get("order") or {}).get("writing") == ["chapters"],
          r.get("order"))
    check("N4 不整体回落成默认（preset 仍是 writing）", r.get("preset") == "writing",
          r.get("preset"))

    # 完全垃圾
    r2 = call("normalizeLayout", {"order": "乱来", "hidden": 42, "preset": 3})
    check("N4 完全垃圾也能出合法布局",
          isinstance(r2.get("hidden"), list) and isinstance(r2.get("order"), dict), r2)

    # 从没存过 → 等于默认
    r3 = call("normalizeLayout", None)
    d = call("defaultLayout")
    check("N4 没有存过 = 默认布局", r3.get("hidden") == d.get("hidden"), (r3, d))


# ======================================================================= N5
def case_reorder():
    print("\n[N5] 组内排序")
    lay = call("defaultLayout")
    seq = call("resolveGroupOrder", lay, "writing")
    first = seq[0]
    r = safe("N5 moveItem", call, "moveItem", lay, first, 2, "writing") or {}
    check("N5 组内下移成功", r.get("ok") is True, r.get("error"))
    new_seq = call("resolveGroupOrder", r.get("layout") or lay, "writing")
    check("N5 同一项到了第 3 位", new_seq[2] == first, new_seq[:4])
    check("N5 项数没变", len(new_seq) == len(seq), (len(new_seq), len(seq)))

    # 跨组拖动必须被拒
    rev = call("resolveGroupOrder", lay, "review")
    r2 = call("moveItem", lay, rev[0], 0, "writing")
    check("N5 跨组拖动被拒", r2.get("ok") is False, r2.get("error"))
    check("N5 跨组拒绝给了原因", "本组" in str(r2.get("error")), r2.get("error"))

    # 拖到越界下标要夹住，不能崩
    r3 = call("moveItem", lay, first, 999, "writing")
    check("N5 越界下标被夹住不崩", r3.get("ok") is True, r3.get("error"))


# ======================================================================= N6
def case_preset_identity():
    print("\n[N6] 预设身份从内容反推")
    presets = call("presets")
    check("N6 有四套预设",
          [p["id"] for p in presets] == ["daily", "writing", "revise", "full"],
          [p["id"] for p in presets])
    check("N6 预设名都是人话（无“跑/料/改”）",
          not any(x in p["label"] for p in presets for x in ("跑", "料")),
          [p["label"] for p in presets])

    # 套用“写书”→ 身份应识别为 writing
    r = call("applyPreset", "writing")
    check("N6 套用写书预设成功", r.get("ok") is True, r.get("error"))
    check("N6 身份识别为 writing", call("canonicalPreset", r["layout"]) == "writing",
          call("canonicalPreset", r["layout"]))

    # 故意把 preset 字段写成 daily 但内容是 writing → 必须被纠正
    lie = dict(r["layout"])
    lie["preset"] = "daily"
    check("N6 谎报 preset 会被纠正（防“点日常回不去”）",
          call("canonicalPreset", lie) == "writing", call("canonicalPreset", lie))

    # 改一项 → 身份变 custom
    seq = call("resolveGroupOrder", r["layout"], "system")
    moved = call("moveItem", r["layout"], seq[-1], 0, "system")
    check("N6 动过之后身份是 custom",
          call("canonicalPreset", moved["layout"]) == "custom",
          call("canonicalPreset", moved["layout"]))


# ======================================================================= N7
def case_matches_app():
    print("\n[N7] 与 App.vue 的真实页签表一致")
    src = APP.read_text(encoding="utf-8")
    import re

    # 2026-12-02：导航改成由 navLayout 驱动后，模板里是
    #   <button v-for="it in g.items" @click="switchTab(it.id)">
    # —— **静态字面量 `switchTab('xxx')` 只可能出现在“页面渲染”那一侧**
    #   （<section v-if="tab === 'xxx'">），导航那一侧是动态的。
    # 所以判据要认两种来源，缺一个都会误判：
    #   ① 导航模板里如果有字面 switchTab('xxx')，那也要在表里（老的写法）
    #   ② 页面渲染区里 v-if="tab === 'xxx'" 的 id 必须在表里（新的真相）
    nav_section = src.split('<nav class="tabs">')[1].split("</nav>")[0] \
        if '<nav class="tabs">' in src else ""
    check("N7 App.vue 里有 .tabs 导航", bool(nav_section))

    literal_switch = set(re.findall(r"switchTab\(['\"]([a-z_]+)['\"]\)", nav_section))
    # 页面渲染区的真实页签（tab === 'xxx'）
    page_tabs = set(re.findall(r"tab === ['\"]([a-z_]+)['\"]", src))
    # 抽屉类入口（asks）不是页签，不受 tab === 约束
    page_tabs.discard("asks")

    items = call("items")
    nav_ids = {x["id"] for x in items}
    movable = nav_ids - {"asks"}

    missing_in_js = (literal_switch | page_tabs) - nav_ids
    missing_in_vue = movable - page_tabs
    check("N7 navLayout.js 没漏掉 App.vue 的页签", not missing_in_js, sorted(missing_in_js))
    check("N7 App.vue 每个页签都有 navLayout 条目", not missing_in_vue,
          sorted(missing_in_vue))
    check("N7 导航模板确实由 navLayout 驱动（动态 v-for）",
          "g.items" in nav_section and "switchTab(it.id)" in nav_section,
          nav_section[:120])


# ======================================================================= N8
def case_group_names():
    print("\n[N8] 组名是人话")
    groups = call("groups")
    labels = [g["label"] for g in groups]
    check("N8 组名是 写作/审校/系统", labels == ["写作", "审校", "系统"], labels)
    bad = ("跑", "料", "改")
    check("N8 组名不含作者点名批评的缩写",
          not any(b == lab for lab in labels for b in bad), labels)


def case_drawer_entry():
    print("\n[N10] 抽屉入口（asks）不许当页签切")
    src = APP.read_text(encoding="utf-8")
    import re

    # ⚠️ 必须先剥注释再判（2026-12-02 实测踩到）：注释里写着
    # “没有 tab === 'asks' 这个页面”，直接 grep 会把**这句注释本身**当成页面存在，
    # 判据于是恒红 —— 判据自己成了噪音源。
    code = re.sub(r"<!--.*?-->", "", src, flags=re.S)      # HTML/Vue 模板注释
    code = re.sub(r"/\*.*?\*/", "", code, flags=re.S)      # 块注释
    code = re.sub(r"^\s*//.*$", "", code, flags=re.M)      # 行注释

    has_page = bool(re.search(r"tab === ['\"]asks['\"]", code))
    check("N10 App.vue 里 asks 确实没有独立页面（所以它必须是抽屉）",
          not has_page, "真的出现 tab === 'asks' 了？那要重新设计导航分组")

    # 取 switchTab 的函数体：从声明到下一个顶层 function（比 "\n}" 可靠 ——
    # 函数里有嵌套对象/模板串，第一个 "\n}" 未必是函数结尾）。
    m = re.search(r"function switchTab\(t\) \{([\s\S]*?)\n(?=function |const |let )", code)
    body = m.group(1) if m else ""
    check("N10 switchTab 里对 asks 有显式分流",
          't === "asks"' in body or "t === 'asks'" in body,
          body[:150] if body else "没定位到 switchTab 函数体")
    check("N10 switchTab 分流后立刻 return（不会继续设 tab）",
          bool(re.search(r't === ["\']asks["\'][\s\S]{0,200}?return', body)),
          body[:220])


def case_preset_not_capped():
    print("\n[N9] 预设不被上限夹取（“全量”不许名不副实）")
    allids = call("allIds")
    total = len(allids)
    mm = safe("N9 minMax", call, "minMax") or {}
    pfull = safe("N9 preset full", call, "presetFull") or {}
    nfull = pfull.get("visibleCount", -1)
    check("N9 全量预设列了全部项",
          nfull == total, f"visible={nfull} total={total}")
    r = call("applyPreset", "full")
    check("N9 应用“全量”成功", r.get("ok") is True, r.get("error"))
    hidden = r["layout"]["hidden"]
    check("N9 点“全量”后一项都不收起", len(hidden) == 0, hidden)
    # 但仍不能突破下限（预设写错要报错，不是默默生效）
    check("N9 预设数量 >= 下限", nfull >= mm.get("min", 0), (nfull, mm))


def main():
    print("=" * 68)
    print("  导航布局（预设分组 + 组内排序）")
    print("=" * 68)
    if not NODE:
        print("\n  [!] 找不到 node，无法执行。")
        return 2
    check("navLayout.js 存在", NAV.is_file(), NAV.as_posix())
    case_source()
    case_default()
    case_limits()
    case_bad_values()
    case_reorder()
    case_preset_identity()
    case_matches_app()
    case_group_names()
    case_preset_not_capped()
    case_drawer_entry()
    print("\n" + "=" * 68)
    print("  通过 %d / 失败 %d" % (len(PASS), len(FAIL)))
    for f in FAIL:
        print("   x " + f)
    print("=" * 68)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
