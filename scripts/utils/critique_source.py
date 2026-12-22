# -*- coding: utf-8 -*-
"""正文源：列文件、切段落、按原句定位上下文。只读，独立于账。

## 为什么单独一个模块

账（`critique_map`）只管判断；正文的读取与定位是另一件事，放一起会长成一团。
本模块只做三件：

- `list_sources(texts_dir)`：有哪些可读的正文（md / txt / docx）
- `paragraphs(path)`：把一篇切成段落（docx 按 `</w:p>`，md 按空行）
- `locate(texts_dir, quote)`：这句原话在哪一篇、哪一段，前后各一段

## 边界

- 只读，不写任何正文。
- 不做模糊匹配：归一后整段包含才算命中；找不到就说找不到。
- docx 只在内存里解压读 xml，不落任何临时文件。
"""
from __future__ import annotations

import re
import zipfile
from pathlib import Path

TEXT_SUFFIXES = (".md", ".txt", ".docx")


def _norm(text):
    return "".join(re.findall(r"[A-Za-z0-9\u4e00-\u9fff]+", str(text or "")))


def _docx_paragraphs(path):
    """docx 按段落切：`</w:p>` 是段尾。目录页的域码残留在正文里，不做过滤（定位不靠它）。"""
    try:
        with zipfile.ZipFile(str(path)) as z:
            xml = z.read("word/document.xml").decode("utf-8", "replace")
    except (OSError, KeyError, zipfile.BadZipFile):
        return []
    xml = xml.replace("</w:p>", "\x00")
    parts = [re.sub(r"<[^>]+>", "", p) for p in xml.split("\x00")]
    return [p.strip() for p in parts if p.strip()]


def _plain_paragraphs(path):
    try:
        text = path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return []
    return [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]


def paragraphs(path):
    p = Path(path)
    if p.suffix.lower() == ".docx":
        return _docx_paragraphs(p)
    if p.suffix.lower() in (".md", ".txt"):
        return _plain_paragraphs(p)
    return []


def list_sources(texts_dir):
    """列可读正文。按名字排序，带段落数（读一次才知道，文件多时略慢，可接受）。"""
    base = Path(texts_dir)
    out = []
    if not base.is_dir():
        return out
    for p in sorted(base.rglob("*")):
        if p.suffix.lower() not in TEXT_SUFFIXES:
            continue
        out.append({"name": p.name, "path": str(p), "kind": p.suffix.lower().lstrip("."),
                    "paragraphs": len(paragraphs(p))})
    return out


_CHAPTER = re.compile(r"^第[一二三四五六七八九十百零〇0-9]+章")


def _chapter_of(paras, i):
    """往上找最近的一行"第 N 章"当所在章节标题。找不到就给空，不猜。"""
    for j in range(i, -1, -1):
        if _CHAPTER.match(paras[j]):
            return paras[j][:40]
    return ""


def locate(texts_dir, quote, book=""):
    """按原句找位置。返回 {file, index, text, before, after} 或 None。

    `book` 给了就只在那本书的文件里找（文件名包含书名即算），避免跨书误命中。
    """
    q = _norm(quote)
    if not q:
        return None
    base = Path(texts_dir)
    if not base.is_dir():
        return None
    for p in sorted(base.rglob("*")):
        if p.suffix.lower() not in TEXT_SUFFIXES:
            continue
        if book and book not in p.name and book not in str(p.parent):
            continue
        paras = paragraphs(p)
        for i, para in enumerate(paras):
            if q in _norm(para):
                return {
                    "file": str(p), "name": p.name, "index": i,
                    "chapter": _chapter_of(paras, i),
                    "text": para,
                    "before": "\n".join(paras[max(0, i - 2):i]),
                    "after": "\n".join(paras[i + 1:i + 3]),
                }
    return None
