# -*- coding: utf-8 -*-
"""候选依据封条（2026-12-22）。

给 AI 生成的候选加一张“依据封条”：生成时读到的文件内容指纹 + 生成输入指纹。
作者选定/采用候选时，用当前盘上内容重算；对不上就拒收，不悄悄用旧依据。

## 为什么需要它

候选生成后、作者点“选用”前，作者可能改过章大纲/正文/设定；或者文件所在层
已经变了（raw → checked → refined）。这时旧候选若照常落盘，等于把基于旧版文字
的修改覆盖到新版上。本模块只做确定性校验，**不调用模型、不写任何用户文件**。

## 边界

- 只负责“依据还在不在”，不判断候选文字好不好；
- 指纹是 UTF-8 文本的 SHA-256（sha256_text），不依赖第三方库；
- 对外行为与数据结构按公开描述独立实现。行为参考来自对
  AI_NovelGenerator（AGPL-3.0）的只读调研；**本模块没有复制其源代码**，
  详见本机评估报告（docs/，不随安装包分发）与 THIRD-PARTY.md 的“研究参考”一节。
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

SCHEMA = 1


def _canonical(value: Any) -> str:
    """稳定序列化：键排序、无多余空白、不把 NaN 伪装成 JSON。"""
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False)


def sha256_text(text: str) -> str:
    """UTF-8 文本的 SHA-256（空值按空串算）。"""
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def sha256_file(path: str | Path) -> str:
    """按 UTF-8 读取文件后取指纹；读不到直接抛错，不返回假值。"""
    return sha256_text(Path(path).read_text(encoding="utf-8"))


def fingerprint_inputs(inputs: Any) -> str:
    """生成输入指纹：对可 JSON 序列化的输入取稳定 SHA-256。"""
    return hashlib.sha256(_canonical(inputs).encode("utf-8")).hexdigest()


def source_ref(*, resource_type: str, resource_id: str, sha256: str = "",
               path: str = "", version: Any = None) -> Dict[str, Any]:
    """构造一条来源引用；未知字段不写入（契约固定）。"""
    rt = str(resource_type or "").strip()
    rid = str(resource_id if resource_id is not None else "").strip()
    if not rt or not rid:
        raise ValueError("来源引用必须有 resource_type 与 id")
    ref: Dict[str, Any] = {"resource_type": rt, "id": rid}
    if path:
        ref["path"] = str(path).replace("\\", "/")
    if sha256:
        ref["sha256"] = str(sha256)
    if version is not None:
        ref["version"] = version
    return ref


def file_ref(root: str | Path, resource_type: str, resource_id: str,
             path: str | Path) -> Optional[Dict[str, Any]]:
    """把一个真实文件变成来源引用。文件不存在返回 None（不制造空指纹）。

    `path` 相对 `root` 解析；引用里的 `path` 尽量存相对项目根的 POSIX 路径，
    这样整本书换目录后“依据是否变化”的判据仍然成立。
    """
    rootp = Path(root).resolve()
    p = Path(path)
    if not p.is_absolute():
        p = rootp / p
    if not p.is_file():
        return None
    try:
        rel = p.resolve().relative_to(rootp).as_posix()
    except ValueError:
        rel = p.resolve().as_posix()
    return source_ref(resource_type=resource_type, resource_id=resource_id,
                      path=rel, sha256=sha256_file(p))


def _clean_source(ref: Any) -> Dict[str, Any]:
    if not isinstance(ref, dict):
        raise ValueError("source_ref 必须是对象")
    return source_ref(
        resource_type=ref.get("resource_type"),
        resource_id=ref.get("id"),
        sha256=ref.get("sha256") or "",
        path=ref.get("path") or "",
        version=ref.get("version"),
    )


def _source_key(ref: Dict[str, Any]) -> tuple:
    return (str(ref.get("resource_type") or ""), str(ref.get("id") or ""))


def build_basis(*, workflow: str, step: str,
                inputs: Optional[Any] = None,
                sources: Optional[Iterable[Any]] = None) -> Dict[str, Any]:
    """构造依据封条。

    `inputs` 是要随候选一起固定的生成输入（会存指纹，不存原文）；
    `sources` 是生成时读到的真实资源（每项至少 resource_type + id，
    通常再带 path + sha256）。同一种资源只能出现一次 —— 两份不同版本
    混在同一条依据里，校验时会说不清哪一份算数。
    """
    wf = str(workflow or "").strip()
    st = str(step or "").strip()
    if not wf or not st:
        raise ValueError("依据封条必须有 workflow 与 step")
    clean: List[Dict[str, Any]] = []
    seen = set()
    for raw in sources or []:
        ref = _clean_source(raw)
        key = _source_key(ref)
        if key in seen:
            raise ValueError("来源引用重复：%s:%s" % key)
        seen.add(key)
        clean.append(ref)
    clean.sort(key=lambda r: (_source_key(r), r.get("path", "")))
    return {
        "schema": SCHEMA,
        "workflow": wf,
        "step": st,
        "input_fingerprint": fingerprint_inputs({} if inputs is None else inputs),
        "source_refs": clean,
    }


def _index_sources(sources: Optional[Iterable[Any]]) -> Dict[tuple, Dict[str, Any]]:
    out: Dict[tuple, Dict[str, Any]] = {}
    for raw in sources or []:
        ref = _clean_source(raw)
        out[_source_key(ref)] = ref
    return out


def verify_basis(basis: Any, *, current_sources: Optional[Iterable[Any]] = None,
                 current_inputs: Optional[Any] = None) -> Dict[str, Any]:
    """复核依据封条。返回 {ok, problems[], summary}，不抛异常、不写盘。

    - `current_sources` 是当前盘上真实资源列表；缺了某个依据引用 → 不通过；
    - `current_inputs` 给了就不重新算输入指纹，与封条不一致 → 不通过；
      调用方没有输入可复核时不传（此时只校验来源）。
    """
    problems: List[Dict[str, str]] = []
    if not isinstance(basis, dict) or basis.get("schema") != SCHEMA:
        problems.append({"kind": "basis_invalid",
                         "message": "候选缺少有效的依据封条，请重新生成候选"})
        return {"ok": False, "problems": problems,
                "summary": "候选缺少有效的依据封条，请重新生成候选"}
    wf = basis.get("workflow")
    st = basis.get("step")
    if not isinstance(wf, str) or not wf or not isinstance(st, str) or not st:
        problems.append({"kind": "basis_invalid",
                         "message": "候选依据封条的工作流信息不完整，请重新生成候选"})

    current = _index_sources(current_sources)
    for ref in basis.get("source_refs") or []:
        key = _source_key(ref)
        cur = current.get(key)
        label = "%s:%s" % key
        if cur is None:
            problems.append({"kind": "source_missing",
                             "message": "依据里的资源已找不到：%s" % label})
            continue
        if ref.get("sha256") and cur.get("sha256") != ref.get("sha256"):
            problems.append({"kind": "source_changed",
                             "message": "依据里的资源内容已变化：%s" % label})
        if ref.get("path") and cur.get("path") and ref.get("path") != cur.get("path"):
            problems.append({"kind": "source_path_changed",
                             "message": "依据里的资源位置已变化：%s" % label})
        if ref.get("version") is not None and cur.get("version") != ref.get("version"):
            problems.append({"kind": "source_version_changed",
                             "message": "依据里的资源版本已变化：%s" % label})

    if current_inputs is not None:
        if fingerprint_inputs(current_inputs) != basis.get("input_fingerprint"):
            problems.append({"kind": "inputs_changed",
                             "message": "生成候选时的输入已变化，不能沿用旧候选"})

    summary = "；".join(p["message"] for p in problems[:3])
    if len(problems) > 3:
        summary += "（另有 %d 项）" % (len(problems) - 3)
    return {"ok": not problems, "problems": problems, "summary": summary}


def problem_codes(verification: Dict[str, Any]) -> List[str]:
    """从 verify_basis 的返回值里取出问题类型（供调用方/测试按类判断）。"""
    return [p.get("kind", "") for p in (verification or {}).get("problems") or []]
