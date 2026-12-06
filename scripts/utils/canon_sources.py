# -*- coding: utf-8 -*-
"""给 canon_qa 补“无书也能查”：素材卡 + 设定库（Obsidian 库）纳入取证源。

作者 2026-12-06 原话：
> “没有书难道问不了吗？而且工作区没有书才是开工常态。”

病根：`ask()` 只扫 `data/chapters/`，于是开工阶段（还没有正文）永远答“没东西可查”。
但那时作者手上是有东西的：`materials/raw/` 的卡、`materials/original_scraps/` 的碎片、
以及配置好的 Obsidian 设定库。这三处都是“书上写了什么”的正当来源。

做法：把“取证源”统一成 [{kind, label, rel, text}]：
- 正文（chapters，kind="正文"，带 chapter 号）
- 素材卡 / 碎片（kind="素材"）
- 设定库（kind="设定库"，只在配了 obsidian.vault_path 时扫，只读、限量）
`_mentions` 遍历统一源，命中里带 `kind` 与 `label`，界面/CLI 直接显示“出处是正文还是素材/库”。
"""
import io
import os
from pathlib import Path

MAX_VAULT_FILES = 400          # 设定库最多扫这么多篇（防止几万篇把一次查询拖死）
MAX_VAULT_BYTES = 400_000      # 单篇最多读这么多字节
MATERIAL_GLOBS = ("*.md", "*.txt", "*.markdown")


def _read(p, limit=MAX_VAULT_BYTES):
    try:
        with io.open(p, encoding="utf-8", errors="replace") as f:
            return f.read(limit)
    except OSError:
        return ""


def _vault_root(root):
    """读 config/system.yaml 的 obsidian.vault_path（+ system.local.yaml 键级覆盖）。"""
    try:
        from utils.config_io import load_config_yaml
        base = Path(root)
        cfg = load_config_yaml(str(base / "config" / "system.yaml"), default={}) or {}
        obs = cfg.get("obsidian") if isinstance(cfg.get("obsidian"), dict) else {}
        vp = str(obs.get("vault_path") or "").strip()
        local_p = base / "config" / "system.local.yaml"
        if local_p.is_file():
            local = load_config_yaml(str(local_p), default={}) or {}
            lo = local.get("obsidian") if isinstance(local.get("obsidian"), dict) else {}
            vp = str(lo.get("vault_path") or vp).strip()
            skip = lo.get("skip_dirs") or obs.get("skip_dirs") or []
        else:
            skip = obs.get("skip_dirs") or []
        return (Path(vp) if vp else None), [str(s) for s in (skip or []) if str(s).strip()]
    except Exception:                                          # noqa: BLE001
        return None, []


def doc_sources(root):
    """工作区里除正文之外的取证源：素材卡 / 碎片 / 设定库。返回 [{kind,label,rel,text}]。"""
    root = Path(root)
    out = []
    for rel_dir, kind in (("materials/raw", "素材"), ("materials/original_scraps", "素材")):
        d = root / rel_dir
        if not d.is_dir():
            continue
        for f in sorted(d.rglob("*")):
            if not f.is_file() or f.suffix.lower() not in (".md", ".txt", ".markdown"):
                continue
            try:
                rel = str(f.relative_to(root)).replace("\\", "/")
            except ValueError:
                rel = str(f)
            out.append({"kind": kind, "label": f.name, "rel": rel, "text": _read(f)})
    vp, skip = _vault_root(root)
    if vp and vp.is_dir():
        n = 0
        for f in sorted(vp.rglob("*.md")):
            if n >= MAX_VAULT_FILES:
                break
            s = str(f)
            if any(k and k in s for k in skip):
                continue
            try:
                rel = str(f.relative_to(vp)).replace("\\", "/")
            except ValueError:
                rel = f.name
            out.append({"kind": "设定库", "label": rel, "rel": "vault:" + rel,
                        "text": _read(f)})
            n += 1
    return out


def scan_docs(docs, aliases, attrs=None, need_attr=False):
    """在非正文来源里找命中行；形状与 `_mentions` 一致（多带 kind/label）。

    ⚠ 与正文不同的一条：**素材卡/库文档是“整篇一个条目”**，实体名通常只写在标题
    （`# 势力：灯枢堂`），正文行里不会再重复一遍。所以先判“整篇有没有提到对象”，
    提到了再看行的内容：
      · 有 attrs → 收含 attrs 的行（不再要求同行出现对象名）；
      · 无 attrs → 收含对象名的行；一行都没有就收第一行非空行（标题即出处）。
    不这么做，素材卡永远查不出东西 —— 这是作者拿“只有素材、没有正文”的工作区
    实测打回的那一条。
    """
    hits = []
    for doc in docs or []:
        text = doc.get("text") or ""
        if not text:
            continue
        al = [a for a in (aliases or []) if a]
        doc_has_subject = any(a in text for a in al)
        lines = [(i, ln.strip()) for i, ln in enumerate(text.splitlines(), 1) if ln.strip()]
        picked = []
        if attrs:
            for i, ln in lines:
                matched = [t for t in attrs if t in ln]
                if not matched:
                    continue
                if not doc_has_subject and not any(a in ln for a in al):
                    continue          # 整篇没提对象、这行也没提 → 不是它
                picked.append((i, ln, matched))
        else:
            for i, ln in lines:
                if any(a in ln for a in al):
                    picked.append((i, ln, []))
            if not picked and doc_has_subject and lines:
                picked.append((lines[0][0], lines[0][1], []))
        for i, ln, matched in picked:
            hits.append({"kind": doc.get("kind") or "素材",
                         "label": doc.get("label") or doc.get("rel") or "",
                         "chapter": None, "line": i, "file": doc.get("rel") or "",
                         "quote": ln[:200], "attr": matched})
    return hits


def has_any_source(root):
    """这个工作区里到底有没有任何可查的东西（正文/设定集/素材/库）。"""
    root = Path(root)
    has_text = False
    for rel in ("data/chapters/refined", "data/chapters/checked", "data/chapters/raw"):
        d = root / rel
        if d.is_dir() and any(d.glob("*.md")):
            has_text = True
            break
    has_setting = (root / "data" / "setting" / "setting.json").is_file()
    docs = doc_sources(root)
    return {"text": has_text, "setting": has_setting, "docs": len(docs),
            "materials": sum(1 for d in docs if d["kind"] == "素材"),
            "vault": sum(1 for d in docs if d["kind"] == "设定库")}
