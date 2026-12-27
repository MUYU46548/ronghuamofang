# -*- coding: utf-8 -*-
"""素材管理：扫描 materials/raw/ 下的素材文件。

仅做文件系统级扫描 + 元数据查询，不做 LLM 调用。
"""
import hashlib
import mimetypes
import os
import re
import shutil
import time
from pathlib import Path
from typing import Optional

# 支持的素材扩展名（按 kind 分组）
TEXT_EXTS = {".txt", ".md", ".markdown", ".docx", ".doc"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}
ALL_EXTS = TEXT_EXTS | IMAGE_EXTS

#: 能当文本读写/编辑的扩展名。`.docx` / `.doc` 是二进制文档：可以当素材进
#: stage1（docx 会被提取文本），但不能用 `read_text` 当文本编辑 —— 那会把
#: 二进制按 UTF-8 读成一堆乱码。
EDITABLE_EXTS = {".txt", ".md", ".markdown"}


def _detect_kind(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in TEXT_EXTS:
        return "text"
    if ext in IMAGE_EXTS:
        return "image"
    return "other"


def _md5_of(path: Path, chunk_size: int = 65536) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(chunk_size), b""):
            h.update(chunk)
    return h.hexdigest()


def _sha256_of(path: Path, chunk_size: int = 65536) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(chunk_size), b""):
            h.update(chunk)
    return h.hexdigest()


def _safe_rel(name: str) -> str:
    """校验并规范化素材相对路径。只接受 raw/ 下的相对路径。

    P0（2026-12-27）：素材可能有几百条，允许按子目录分类；但 `../`、绝对路径、
    盘符路径一律拒收 —— 这是文件写盘点，不能借分类之名越界。
    """
    n = str(name or "").strip().replace("\\", "/")
    if not n:
        raise ValueError("文件名必填")
    if n.startswith("/") or re.match(r"^[A-Za-z]:", n):
        raise ValueError("非法文件名（不接受绝对路径）: " + str(name))
    parts = [p for p in n.split("/") if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts):
        raise ValueError("非法文件名: " + str(name))
    if any("\x00" in p for p in parts):
        raise ValueError("非法文件名: " + str(name))
    return "/".join(parts)


def _iter_files(raw_dir: Path):
    """递归列素材文件；跳过 `_` / `.` 开头的子目录（备份/隐藏）。"""
    for p in sorted(raw_dir.rglob("*")):
        if not p.is_file():
            continue
        rel_parts = p.relative_to(raw_dir).parts[:-1]
        if any(part.startswith(("_", ".")) for part in rel_parts):
            continue
        if p.suffix.lower() not in ALL_EXTS:
            continue
        yield p


class MaterialsManager:
    """管理 materials/raw/ 下的素材文件。"""

    def __init__(self, raw_dir: Path):
        self.raw_dir = Path(raw_dir)
        self.raw_dir.mkdir(parents=True, exist_ok=True)

    def list_materials(self) -> dict:
        """列出所有素材文件（按文件名排序）。"""
        items = []
        for p in _iter_files(self.raw_dir):
            ext = p.suffix.lower()
            try:
                st = p.stat()
            except OSError:
                continue
            kind = _detect_kind(p)
            rel = p.relative_to(self.raw_dir).as_posix()
            try:
                sha256 = _sha256_of(p)
            except OSError:
                sha256 = ""
            items.append({
                "name": rel,
                "rel": rel,
                "size": st.st_size,
                "modified": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(st.st_mtime)),
                "kind": kind,
                "ext": ext,
                "md5": _md5_of(p),
                "sha256": sha256,
                "editable": ext in EDITABLE_EXTS,
            })
        return {"dir": str(self.raw_dir), "items": items, "count": len(items)}

    def add_from_path(self, src_path: str, overwrite: bool = False) -> dict:
        """从外部路径复制一份素材到 raw/。"""
        src = Path(src_path)
        if not src.is_file():
            raise FileNotFoundError("源文件不存在: " + str(src))
        if src.suffix.lower() not in ALL_EXTS:
            raise ValueError("不支持的文件类型: " + src.suffix)
        dst = self.raw_dir / src.name
        if dst.exists() and not overwrite:
            raise FileExistsError("素材已存在: " + src.name)
        shutil.copy2(src, dst)
        return {"name": src.name, "size": dst.stat().st_size, "path": str(dst)}

    def create_new(self, name: str, content: str = "") -> dict:
        """新建素材文件（文本类）。"""
        rel = _safe_rel(name)
        ext = Path(rel).suffix.lower()
        if ext not in EDITABLE_EXTS:
            raise ValueError("新建素材仅支持文本类型: " + str(sorted(EDITABLE_EXTS)))
        dst = self.raw_dir / Path(*rel.split("/"))
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(content, encoding="utf-8")
        return {"name": rel, "size": dst.stat().st_size, "path": str(dst)}

    def delete(self, name: str) -> dict:
        """删除素材文件（仅 raw/ 副本）。"""
        rel = _safe_rel(name)
        target = (self.raw_dir / Path(*rel.split("/"))).resolve()
        base = self.raw_dir.resolve()
        try:
            target.relative_to(base)
        except ValueError:
            raise ValueError("路径越界")
        if not target.is_file():
            raise FileNotFoundError("素材不存在: " + rel)
        size = target.stat().st_size
        target.unlink()
        return {"name": rel, "size": size}

    def read_content(self, name: str, max_bytes: int = 2 * 1024 * 1024) -> str:
        """读取素材文本内容（用于预览/编辑）。"""
        rel = _safe_rel(name)
        target = (self.raw_dir / Path(*rel.split("/"))).resolve()
        base = self.raw_dir.resolve()
        try:
            target.relative_to(base)
        except ValueError:
            raise ValueError("路径越界")
        if not target.is_file():
            raise FileNotFoundError("素材不存在: " + rel)
        ext = target.suffix.lower()
        if ext not in EDITABLE_EXTS:
            raise ValueError("该文件类型不能当文本读取（请用“打开”）: " + ext)
        if target.stat().st_size > max_bytes:
            raise ValueError("文件过大（>%dMB）" % (max_bytes // 1024 // 1024))
        return target.read_text(encoding="utf-8", errors="replace")

    def save_content(self, name: str, content: str) -> dict:
        """保存素材文本内容。"""
        rel = _safe_rel(name)
        target = (self.raw_dir / Path(*rel.split("/"))).resolve()
        base = self.raw_dir.resolve()
        try:
            target.relative_to(base)
        except ValueError:
            raise ValueError("路径越界")
        if not target.is_file():
            raise FileNotFoundError("素材不存在: " + rel)
        ext = target.suffix.lower()
        if ext not in EDITABLE_EXTS:
            raise ValueError("该文件类型不可写（非文本）: " + ext)
        target.write_text(content, encoding="utf-8")
        return {"name": rel, "size": target.stat().st_size}
