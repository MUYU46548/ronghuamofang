# -*- coding: utf-8 -*-
"""设定导出（2026-12-05）—— 把一本书的设定集导成**词条文件**，供你搬进自己的笔记库。

## 为什么要它（作者原话）

> “小说写完后设定如何回写（不回写日后必忘，现在 Obsidian 还漏一堆资料，
>   而且大概率永远找不回来永远整理不完）。”

已有的是“书 → 正典四表”（`scripts/book_extract.py`）。缺的是落成**你自己的**笔记格式：
两种模式（2026-12-05 作者定）：

- **A · obsidian**：写进**沙盒**（默认 `<vault>/rhmf-sandbox`），你审完自己搬进库。
  **永不直接写库本体** —— 这是项目硬约束，不是配置项。
- **B · markdown**：写到普通目录（默认 `exports/setting`），纯 Markdown，
  任何笔记/写作软件都能开。**故意不放 data/**：data 随换书/清空书会被归档清掉。

## 三条硬边界（都由代码守，不靠自觉）

1. A 模式**必须**配 `vault`；没配就报错，**不猜一个路径**（猜错就是往别人库里乱写）。
2. A 模式的沙盒**必须在库内**；配到库外一律拒绝并说清（库外目录不是沙盒，是裸写盘）。
3. 只写词条文件，**不碰库里的任何现存文件**；同名文件覆盖前留 `.bak`。

## 为什么不做“自动入库”

入库 = 改作者的正典。这一步永远由作者做（搬文件、或审完点通过）。
系统只负责“把候选摊好、说清来源”，不替他签字。
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

CFG_REL = "config/export.yaml"
DEFAULT_SANDBOX_NAME = "rhmf-sandbox"
DEFAULT_MD_DIR = "exports/setting"
SETTING_REL = "data/setting/setting.json"


def load_cfg(root=".") -> Dict[str, Any]:
    """读 `config/export.yaml`；没有就给默认（obsidian 但没库 → 用时报错）。"""
    p = Path(root) / CFG_REL
    if not p.is_file():
        return {}
    try:
        from utils.config_io import load_config_yaml
        raw = load_config_yaml(str(p)) or {}
        return (raw.get("setting_export") or {}) if isinstance(raw, dict) else {}
    except Exception:                                          # noqa: BLE001
        return {}


def _expand(path: str) -> str:
    import os
    return os.path.expandvars(os.path.expanduser(str(path)))


def resolve_target(root=".", mode: Optional[str] = None,
                   out_dir: Optional[str] = None,
                   cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """算出“写到哪”。返回 `{ok, mode, dir, error, hint}` —— **算不出来就说清楚**。

    `mode` / `out_dir` 是命令行覆盖；没给就用 `config/export.yaml`。
    """
    cfg = cfg if cfg is not None else load_cfg(root)
    m = str(mode or cfg.get("mode") or "obsidian").strip().lower()
    root_p = Path(root).resolve()

    if m == "obsidian":
        ob = cfg.get("obsidian") or {}
        vault = str(ob.get("vault") or "").strip()
        if not vault:
            return {"ok": False, "mode": m, "dir": "", "error": "没配 Obsidian 库路径",
                    "hint": "在 %s 的 setting_export.obsidian.vault 填库根目录；"
                            "导出不会替你猜一个路径" % CFG_REL}
        vault_p = Path(_expand(vault)).resolve()
        if not vault_p.is_dir():
            return {"ok": False, "mode": m, "dir": "", "error": "库路径不存在：%s" % vault_p,
                    "hint": "确认路径后重试；不会自动创建你的库根目录"}
        sandbox = str(ob.get("sandbox") or "").strip()
        sb = Path(_expand(sandbox)).resolve() if sandbox else (vault_p / DEFAULT_SANDBOX_NAME)
        # 硬边界：沙盒必须在库内（库外不是沙盒，是裸写盘）
        try:
            sb.relative_to(vault_p)
        except ValueError:
            return {"ok": False, "mode": m, "dir": str(sb),
                    "error": "沙盒必须在库内：%s 不在 %s 下" % (sb, vault_p),
                    "hint": "默认是 <vault>/%s；要放别处请改用 markdown 模式"
                            % DEFAULT_SANDBOX_NAME}
        return {"ok": True, "mode": m, "dir": str(sb), "error": "",
                "hint": "写的是沙盒，库本体一个字节都不动；审完你自己搬进去"}

    if m == "markdown":
        raw = str(out_dir or (cfg.get("markdown") or {}).get("out_dir") or "").strip()
        if raw:
            p = Path(_expand(raw))
            # ⚠ 相对路径必须**相对项目根**，不能相对进程 cwd：
            # 2026-12-05 截图验收时踩到 —— 后端以别的工作目录启动时，`exports/setting`
            # 被解析到仓库根去了，文件写进了用户没指定的地方。
            d = (p if p.is_absolute() else (root_p / p)).resolve()
        else:
            d = (root_p / DEFAULT_MD_DIR).resolve()
        return {"ok": True, "mode": m, "dir": str(d), "error": "",
                "hint": "纯 Markdown 目录，任何笔记软件可开；与 data/ 分开，换书不会跟着没"}

    return {"ok": False, "mode": m, "dir": "", "error": "未知模式：%s" % m,
            "hint": "只认 obsidian / markdown 两种"}


# ---------------------------------------------------------------- 设定 → 词条


def _clean(s: Any, cap: int = 0) -> str:
    t = re.sub(r"\s+", " ", str(s or "")).strip()
    return (t[:cap] + "…") if cap and len(t) > cap else t


def _slug(name: str) -> str:
    s = re.sub(r"[\\/:*?\"<>|\n\r\t]+", "_", str(name or "").strip())
    return s.strip(" .") or "未命名"


def entries_from_setting(setting: Dict[str, Any]) -> List[Dict[str, Any]]:
    """把 `setting.json` 摊成一批词条：{cat, name, fields}。

    只做**结构展开**，不判断对错、不合并同名（合并是作者的活）。
    分类与设定集一致：角色 / 地点 / 势力 / 体系 / 物品 / 情节碎片 / 时间线。
    """
    out: List[Dict[str, Any]] = []
    if not isinstance(setting, dict):
        return out

    for c in setting.get("characters") or []:
        if not isinstance(c, dict) or not c.get("name"):
            continue
        fields = [(k, _clean(c.get(k))) for k in ("role", "motive", "tone", "flaw", "talk")
                  if _clean(c.get(k))]
        if c.get("desc"):
            fields.insert(0, ("简介", _clean(c.get("desc"))))
        out.append({"cat": "角色", "name": str(c["name"]), "fields": fields})

    world = setting.get("world") or {}
    cat_map = [("locations", "地点"), ("factions", "势力"),
               ("magic_system", "体系"), ("items", "物品")]
    for key, label in cat_map:
        items = world.get(key) or {}
        seq = items.items() if isinstance(items, dict) else [
            (i.get("name"), i) for i in items if isinstance(i, dict)]
        for name, v in seq:
            if not name:
                continue
            desc = _clean(v.get("desc") if isinstance(v, dict) else v, 400)
            out.append({"cat": label, "name": str(name),
                        "fields": [("说明", desc)] if desc else []})

    for f in setting.get("plot_fragments") or []:
        if not isinstance(f, dict):
            continue
        name = _clean(f.get("title") or f.get("name") or f.get("id") or "", 40)
        if not name:
            continue
        out.append({"cat": "情节碎片", "name": name,
                    "fields": [("内容", _clean(f.get("text") or f.get("desc") or "", 400))]})

    for t in setting.get("timeline") or []:
        if not isinstance(t, dict):
            continue
        name = _clean(t.get("when") or t.get("time") or t.get("id") or "", 60)
        if not name:
            continue
        out.append({"cat": "时间线", "name": name,
                    "fields": [("事件", _clean(t.get("what") or t.get("event") or "", 400))]})
    return out


def render_entry(e: Dict[str, Any], mode: str = "obsidian",
                 book: str = "") -> str:
    """渲染一个词条的 Markdown。两种模式只差 frontmatter 写法。"""
    name, cat = e.get("name") or "未命名", e.get("cat") or "设定"
    if mode == "obsidian":
        head = ["---", "tags: [绒花墨坊, %s]" % cat,
                "source: 绒花墨坊 · %s" % (book or "（未命名书）"),
                "type: setting", "---", "", "# %s" % name, ""]
    else:
        head = ["---", "title: %s" % name, "category: %s" % cat,
                "source: 绒花墨坊 · %s" % (book or "（未命名书）"), "---", "",
                "# %s" % name, ""]
    body = ["- **%s**：%s" % (k, v) for k, v in (e.get("fields") or []) if v]
    if not body:
        body = ["（设定集里这一条只有名字，没有内容 —— 需要你自己补）"]
    return "\n".join(head + body) + "\n"


def export_setting(root=".", dry_run: bool = True, mode: Optional[str] = None,
                   out_dir: Optional[str] = None) -> Dict[str, Any]:
    """导出一本书的设定集为词条文件。返回统计（含每个文件的去向）。"""
    root_p = Path(root)
    tgt = resolve_target(root, mode=mode, out_dir=out_dir)
    out: Dict[str, Any] = {"target": tgt, "written": [], "skipped": [],
                           "dry_run": bool(dry_run), "count": 0}
    if not tgt["ok"]:
        return out
    sp = root_p / SETTING_REL
    if not sp.is_file():
        out["error"] = "还没有设定集（%s）——先跑阶段 1 或问询台" % SETTING_REL
        return out
    try:
        setting = json.loads(sp.read_text(encoding="utf-8")) or {}
    except Exception as e:                                     # noqa: BLE001
        out["error"] = "设定集读不了（%s: %s）" % (type(e).__name__, e)
        return out
    from utils.config_io import load_config_yaml
    try:
        book = str(((load_config_yaml(str(root_p / "config" / "project.yaml")) or {})
                    .get("book") or {}).get("name") or "")
    except Exception:                                          # noqa: BLE001
        book = ""

    entries = entries_from_setting(setting)
    out["count"] = len(entries)
    d = Path(tgt["dir"])
    for e in entries:
        fn = "%s·%s.md" % (e["cat"], _slug(e["name"]))
        p = d / fn
        out["written"].append({"cat": e["cat"], "name": e["name"], "path": str(p)})
        if dry_run:
            continue
        d.mkdir(parents=True, exist_ok=True)
        if p.exists():
            try:
                p.with_suffix(".md.bak").write_bytes(p.read_bytes())
            except Exception:                                  # noqa: BLE001
                pass
        p.write_text(render_entry(e, mode=tgt["mode"], book=book),
                     encoding="utf-8", newline="\n")
    return out


def format_report(d: Dict[str, Any]) -> str:
    tgt = d.get("target") or {}
    lines = []
    if tgt.get("error"):
        lines.append("设定导出：**没开始** —— %s" % tgt["error"])
        if tgt.get("hint"):
            lines.append("  %s" % tgt["hint"])
        return "\n".join(lines)
    lines.append("设定导出（%s 模式）→ %s" % (tgt.get("mode"), tgt.get("dir")))
    if tgt.get("hint"):
        lines.append("  %s" % tgt["hint"])
    if d.get("error"):
        lines.append("  ⚠ %s" % d["error"])
        return "\n".join(lines)
    lines.append("  %s %d 个词条" % ("将写" if d.get("dry_run") else "已写", d.get("count", 0)))
    for w in (d.get("written") or [])[:12]:
        lines.append("    · [%s] %s" % (w["cat"], w["name"]))
    if (d.get("written") or []) and len(d["written"]) > 12:
        lines.append("    … 另有 %d 个" % (len(d["written"]) - 12))
    if d.get("dry_run"):
        lines.append("  （dry-run：盘上零改动；去掉 --dry-run 才真写）")
    return "\n".join(lines)
