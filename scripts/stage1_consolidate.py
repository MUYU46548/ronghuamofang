# -*- coding: utf-8 -*-
"""阶段 1：素材梳理（确定性部分）。

职责（架构文档 v2 4.1）：
- 扫描 materials/raw/ 素材（.txt/.md/.docx），docx 提取文本、其余归一为 UTF-8 Markdown；
- 基础去重：MD5 精确 + difflib 相似度 >0.9（保留最长版本）；
- 输出素材清单 materials_manifest.json 供 LLM 归并设定。

原始碎片（可选，--scraps）：
- 扫描 materials/original_scraps/（用户自由命名、不进 Git 的私人碎片），
  经 scrap_cluster 做确定性聚类/时间轴/前瞻备忘 → data/setting/scraps_index.json；
- LLM 把碎片炼成结构化信息点 → data/setting/scraps_merge.json → 作为**额外输入**
  喂给既有归并任务（碎片本身不落进 materials/raw/，守"碎片与结构化卡片分离"的纪律）。

LLM 归并（提取角色/世界观/情节碎片 → setting.json）由 orchestrator 调子会话完成。
PDF 素材 P0 不支持，扫描时警告并跳过。
"""
import argparse
import difflib
import hashlib
import json
import re
import shutil
import uuid
from pathlib import Path
from datetime import datetime

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from utils.llm_client import make_client
from utils.file_io import read_text, write_text
from utils.template_loader import load_template
from utils.scrap_cluster import collect as collect_scraps, write_index as write_scraps_index
from utils.meta_detect import SUPPORTED_EXTS, is_meta_file, iter_material_files

DEDUP_SIMILARITY = 0.9

SCRAPS_DIR_DEFAULT = "materials/original_scraps"
SCRAPS_INDEX = "data/setting/scraps_index.json"
SCRAPS_MERGE = "data/setting/scraps_merge.json"
STAGE1_STATE_PATH = "data/setting/stage1_state.json"
STAGE1_BATCH_DIR = "data/setting/stage1_batches"
STAGE1_BATCH_EPOCH = "data/setting/stage1_batches/.epoch"
# 清理重归并：不把现有 canon 当输入；用一条不存在的路径就能让既有判据
# （无 canon → 不节流、不写 canon_ref）统一生效，真实的 canon 直到成功
# 重新冻结前都不动。
STAGE1_CLEANUP_NO_CANON = "data/setting/.stage1_cleanup_no_canon.json"
STAGE1_BATCH_CACHE_VERSION = 1
_WORLD_GROUPS = ("locations", "factions", "magic_system", "items")
_WORLD_LABELS = {"locations": "地点", "factions": "势力",
                 "magic_system": "魔法/科技体系", "items": "物品"}


def file_md5(path):
    h = hashlib.md5()
    with open(path, "rb") as f:
        while chunk := f.read(8192):
            h.update(chunk)
    return h.hexdigest()


def normalize_docx(path, out_dir, out_path=None):
    """提取 docx 文本为 Markdown 文件。"""
    from docx import Document
    doc = Document(str(path))
    paras = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    out = Path(out_path) if out_path else (Path(out_dir) / (path.stem + ".md"))
    write_text(out, "\n\n".join(paras) + "\n")
    return out


def normalize_plain(path, out_dir, out_path=None):
    """txt/md 原文归一为 UTF-8 Markdown（编码回退链）。"""
    content = read_text(path)
    out = Path(out_path) if out_path else (Path(out_dir) / (path.stem + ".md"))
    write_text(out, content)
    return out


def _normalized_target(rel: str, out_dir, used=None) -> Path:
    """归一化文件的落点名。子目录用 `__` 拍平，避免同名 `stem.md` 互相覆盖。

    例：`角色/苏芷.md` → `角色__苏芷.md`。极端情况下拍平后仍撞名（例如顶层
    真有个 `角色__苏芷.md`），加 8 位路径哈希区分，仍然是确定性的。
    """
    p = Path(str(rel).replace("\\", "/"))
    parts = [x for x in list(p.parent.parts) + [p.stem] if x not in ("", ".")]
    flat = "__".join(parts) or "material"
    name = flat + ".md"
    if used is not None:
        if name in used:
            h = hashlib.sha1(str(rel).replace("\\", "/").encode("utf-8")).hexdigest()[:8]
            name = flat + "__" + h + ".md"
        used.add(name)
    return Path(out_dir) / name


def _rel_posix(path, base) -> str:
    try:
        return Path(path).resolve().relative_to(Path(base).resolve()).as_posix()
    except Exception:                                         # noqa: BLE001
        return Path(str(path)).name


def _sha256_of(path) -> str:
    from utils.material_ledger import sha256_file
    return sha256_file(path)


def _safe_sha256_of(path) -> str:
    try:
        return _sha256_of(path) if path else ""
    except Exception:                                         # noqa: BLE001
        return ""


# 元文件判据与素材扫描规则统一住在 utils/meta_detect（单一实现）：
# 对账脚本 index_reconcile 用的是同一套判据，两边不许各写一份，否则
# “归并吃了 43 篇、对账说 41 篇”这种分裂必然再次出现。
_is_meta_file = is_meta_file


def scan_materials(materials_dir, normalized_dir, report=None):
    """扫描并归一化素材，返回清单 list[dict]。PDF 警告跳过。

    过滤规则（后缀 / `_` 子目录 / 元文件）全部来自 `utils.meta_detect` ——
    与 `index_reconcile` 共用同一份判据。这里只负责“归一化 + 清单”。

    report（可选 dict）：把**没进 manifest 的文件**也交出去，供进料回执使用：
      meta / unsupported / failed / warnings
    """
    materials_dir = Path(materials_dir)
    normalized_dir = Path(normalized_dir)
    normalized_dir.mkdir(parents=True, exist_ok=True)
    manifest = []
    files, warnings, skipped_meta = iter_material_files(materials_dir)
    if report is not None:
        report.setdefault("meta", [])
        report.setdefault("unsupported", [])
        report.setdefault("failed", [])
        report.setdefault("warnings", [])
        report["warnings"].extend(warnings)
        for meta in skipped_meta:
            report["meta"].append({"source": str(meta),
                                   "name": _rel_posix(meta, materials_dir)})
        # 阶段 1 不读、但盘上真实存在的文件也要列出来（不许“看不见 = 不存在”）
        for p in sorted(materials_dir.rglob("*")):
            if not p.is_file():
                continue
            rel = _rel_posix(p, materials_dir)
            if any(part.startswith(("_", ".")) for part in Path(rel).parts[:-1]):
                continue
            if p.suffix.lower() not in SUPPORTED_EXTS:
                report["unsupported"].append({
                    "source": str(p), "name": rel,
                    "reason": ("PDF 暂不支持" if p.suffix.lower() == ".pdf"
                               else "类型不支持（阶段 1 只读 .md/.txt/.markdown/.docx）"),
                })
    for w in warnings:
        print(f"[WARN] {w}")
    # 跳过时打印，不静默 —— 用户要知道哪些没被吃。
    for meta in skipped_meta:
        print(f"[SKIP] 元文件（登记/说明类，不进归并）: {meta.name}")
    used = set()
    for path in files:
        try:
            rel = _rel_posix(path, materials_dir)
            out = _normalized_target(rel, normalized_dir, used)
            if path.suffix.lower() == ".docx":
                out = normalize_docx(path, normalized_dir, out_path=out)
            else:
                out = normalize_plain(path, normalized_dir, out_path=out)
            manifest.append({
                "source": str(path),
                "normalized": str(out),
                "name": path.stem,
                "normalized_name": out.stem,
                "original_name": path.stem,
                "rel": rel,
                "sha256": _sha256_of(path),
                "words": len(re.sub(r"\s+", "", read_text(out))),
            })
        except Exception as e:
            print(f"[WARN] 归一化失败 {path.name}: {e}")
            if report is not None:
                report["failed"].append({"source": str(path),
                                         "name": _rel_posix(path, materials_dir),
                                         "reason": str(e)[:200]})
    return manifest


def dedup(manifest, threshold=DEDUP_SIMILARITY):
    """基础去重：MD5 精确 + difflib 相似。返回 (保留清单, 移除清单)。"""
    by_hash = {}
    for item in manifest:
        by_hash.setdefault(file_md5(item["normalized"]), []).append(item)
    kept, removed = [], []
    for group in by_hash.values():
        if len(group) > 1:
            best = max(group, key=lambda x: x["words"])
            kept.append(best)
            removed.extend(x for x in group if x is not best)
        else:
            kept.append(group[0])
    # 相似度去重（不同 MD5 但内容高度相似）
    kept.sort(key=lambda x: x["words"], reverse=True)
    unique = []
    for item in kept:
        if any(difflib.SequenceMatcher(None,
                read_text(item["normalized"]), read_text(k["normalized"])).ratio() > threshold
               for k in unique):
            removed.append(item)
        else:
            unique.append(item)
    return unique, removed


def manifest_fingerprint(manifest, extra_fingerprints=()):
    """素材清单内容指纹：归一化文件内容的 sha256（与 mtime 无关）。

    用于判断"素材是否有实质变化"——只有内容变化才触发设定集重新归并，
    修复此前"设定集已存在即复用、新素材永远进不了 setting.json"的问题。

    extra_fingerprints 用于把**原始碎片**一并折进指纹：碎片不进 materials/raw/，
    若不计入指纹，用户改了碎片重跑会得到"素材无变化，复用设定集"——功能等于没接线。
    注意必须传碎片**内容**指纹（scrap_cluster 的 content_fingerprint），
    不能传 scraps_index.json 的文件字节：后者含 generated_at 等易变字段，
    会让每次运行都误判为"素材有变化"，把设定集反复重归并（烧钱）。
    """
    h = hashlib.sha256()
    for item in sorted(manifest, key=lambda x: x["source"]):
        try:
            with open(item["normalized"], "rb") as f:
                h.update(f.read())
        except OSError:
            h.update(b"<missing>")
    for fp in extra_fingerprints:
        h.update(b"\x01")
        h.update((fp or "").encode("utf-8"))
    return h.hexdigest()


def _write_manifest(manifest, removed, path, fingerprint=None):
    """写素材清单（带内容指纹）。"""
    write_text(path, json.dumps(
        {"count": len(manifest), "removed_count": len(removed),
         "materials": manifest, "removed": removed,
         "_fingerprint": fingerprint},
        ensure_ascii=False, indent=2))


def _load_prev_fingerprint(manifest_path):
    try:
        prev = json.loads(read_text(manifest_path))
        return prev.get("_fingerprint")
    except (json.JSONDecodeError, ValueError, FileNotFoundError):
        return None


def _norm_source_token(s) -> str:
    s = str(s or "").strip().strip("`'\"“”‘’《》")
    s = s.replace("\\", "/")
    s = re.sub(r"\s+", "", s)
    for ext in (".markdown", ".md", ".txt", ".docx", ".doc"):
        if s.lower().endswith(ext):
            s = s[:-len(ext)]
            break
    return s.lower()


def _intake_aliases(item, orig_counts) -> set:
    """一份清单条目可能被 setting 的 `source` 用哪些名字指到。"""
    aliases = set()
    name = str(item.get("name") or "").strip()
    if name and orig_counts.get(name, 0) <= 1:
        aliases.add(name)
    rel = str(item.get("rel") or item.get("source") or "").replace("\\", "/")
    if rel:
        p = Path(rel)
        aliases.add(p.as_posix())
        aliases.add(p.with_suffix("").as_posix())
        aliases.add(p.with_suffix("").as_posix().replace("/", "__"))
    orig = str(item.get("original_name") or "").strip()
    if orig and orig_counts.get(orig, 0) <= 1:
        aliases.add(orig)
    norm = Path(str(item.get("normalized") or "")).stem
    if norm:
        aliases.add(norm)
    return {_norm_source_token(a) for a in aliases if _norm_source_token(a)}


def _pending_material_paths_detail(normalized_dir, setting_path="data/setting/setting.json",
                                   canon_path="data/setting/canon.json", manifest=None):
    """同 `_pending_material_paths`，但额外返回被节流（已定稿）的路径。"""
    d = Path(normalized_dir)
    if manifest is None:
        all_files = sorted(f for f in d.glob("*.md") if f.is_file())
    else:
        all_files = [Path(it.get("normalized")) for it in manifest
                     if isinstance(it, dict) and it.get("normalized")]
    if not all_files:
        return [], [], "没有待归并素材"
    if not Path(canon_path).exists():
        return all_files, [], "无 canon 快照（定稿无承载）→ 全量素材进 prompt（不节流）"
    sp = Path(setting_path)
    if not sp.exists():
        return all_files, [], "首轮（无上一轮设定集）→ 全量素材进 prompt"
    try:
        from utils.material_state import adopted_sources
        setting = json.loads(read_text(sp))
        adopted = adopted_sources(setting)
    except Exception as e:                                    # noqa: BLE001
        return all_files, [], "节流判据计算失败（%s）→ 退回全量" % type(e).__name__
    if not adopted:
        return all_files, [], "上轮条目无 adopted 标注（首轮/旧数据）→ 全量素材进 prompt"
    adopted_norm = {_norm_source_token(x) for x in adopted if _norm_source_token(x)}
    if manifest is None:
        kept = [f for f in all_files if f.stem not in adopted]
        return kept, [f for f in all_files if f.stem in adopted], (
            "排除 %d 个已定稿素材（adopted），保留 %d 个" % (
                len(all_files) - len(kept), len(kept)))
    # 清单模式：用全部别名匹配，避免子目录同名卡把另一个也误节流（宁多勿漏）
    orig_counts = {}
    for it in manifest:
        o = str((it or {}).get("original_name") or "").strip()
        if o:
            orig_counts[o] = orig_counts.get(o, 0) + 1
    kept, throttled = [], []
    for it in manifest:
        if not isinstance(it, dict) or not it.get("normalized"):
            continue
        f = Path(it["normalized"])
        if _intake_aliases(it, orig_counts) & adopted_norm:
            throttled.append(f)
        else:
            kept.append(f)
    return kept, throttled, "排除 %d 个已定稿素材（adopted），保留 %d 个" % (
        len(throttled), len(kept))


def _pending_material_paths(normalized_dir, setting_path="data/setting/setting.json",
                            canon_path="data/setting/canon.json", manifest=None):
    """B1 进料节流：算出“本轮仍要交给模型看”的素材文件（绝对路径），并给出说明。

    判据 = **上一轮 stage1 收尾时 `apply_status` 写进 setting 条目的 `status`**：
    `status == adopted` 的条目，其 `source` 指向的素材即“已定稿”——本轮不再把
    原文交给模型（定稿细节由 canon 快照承担）。`uncertain` 条目的素材**照旧进**
    （存疑要重看原文）；纯新增素材（还没进任何条目）自然也进。

    ⚠️ 刻意**不现场跑 `audit()`**：audit 的 status 按**卡片名**给的是“这张卡质量如何”
    （有无冲突、够不够详细），不是“这个素材是否已被归并定稿”。拿它当定稿判据会把
    **新增但无冲突的卡**误判成已定稿而整篇剔除 —— 那等于**丢素材**（实测踩到：一套
    20 张卡的素材被排除 20 张）。所以只信条目上**已经存在**的 status（上轮 apply_status 写的）。

    **节流的前提是“定稿有承载”**：adopted 素材的原文之所以能不贴，是因为其内容
    已在 canon 快照里。canon 不存在（用户未审批 / 尚未冻结）时若照样剔除，模型就
    **彻底看不到**那些素材 —— 那是丢上下文，不是省 token。所以 canon 缺失一律不节流。

    旧数据/首轮：条目没有 status → `adopted_sources` 返回空 → **全量进**（宁多勿漏）。
    任何异常同样退回全量：节流是优化，绝不能把“省 token”变成“丢素材”。
    """
    kept, _throttled, note = _pending_material_paths_detail(
        normalized_dir, setting_path, canon_path, manifest=manifest)
    return kept, note


def build_setting_task(proj, manifest_path, normalized_dir, extra_inputs=(),
                       canon_path="data/setting/canon.json",
                       setting_path="data/setting/setting.json",
                       manifest=None, pending_override=None,
                       base_input=None, batch_note=""):
    """构建设定集归并任务。extra_inputs 为额外输入文件（如碎片提炼结果）。

    B1 进料节流（2026-10-03）：**不再引用整个归一化目录**。
    旧写法 `- 归一化素材目录: <dir>/ 下的 *.md` 会被 `llm_client.inline_inputs()`
    按目录 `glob("*.md")` **全量内联**进 prompt —— 多回合迭代时 adopted 素材每轮
    重贴一遍，越跑越贵。现在改为**逐文件列出未定稿素材**，已定稿的由 canon 快照承担。

    ⚠️“不引用目录”是节流生效的**必要条件**：只要 body 里还留着目录引用（`下的
    *.md`），inline_inputs 就会照旧全量内联，改了模板也白改 —— 测试有护栏钉这一点。
    """
    from utils.material_state import status_context_section
    canon = Path(canon_path)
    if pending_override is not None:
        pending = [Path(p) for p in pending_override]
        note = "分批归并：本批 %d 篇（不再按 canon 节流，批次由调用方划定）" % len(pending)
    else:
        pending, note = _pending_material_paths(normalized_dir, setting_path, canon_path,
                                                manifest=manifest)
    print("[stage1] 进料节流：" + note)
    pending_block = ("\n".join("- %s" % f.resolve() for f in pending)
                     or "- （本轮无未定稿素材：新增为 0，只需按 canon 核对定稿一致性）")
    canon_ref = ""
    if canon.exists():
        canon_ref = ("- 已定稿设定（canon 快照）: %s\n"
                     "  （上一轮已拍板的**定稿**，勿重复推导，只需把新素材并入；"
                     "与新素材冲突时以 canon 为准）" % canon.resolve())
    extra_lines = ["- 碎片提炼结果: %s" % Path(p).resolve()
                   for p in extra_inputs if p]
    if base_input:
        extra_lines.append(
            "- 上一轮/上一批累计稿（未定稿中间稿，只用于续写累计；不是新的作者定稿）: %s"
            % Path(base_input).resolve())
    extra = "\n".join(extra_lines)
    _, body = load_template("stage1_materials.md", {
        "path_manifest": Path(manifest_path).resolve(),
        "path_setting": Path(setting_path).resolve(),
        "pending_inputs": pending_block,
        "canon_ref": canon_ref,
        "extra_inputs": extra,
        # A3 唯一状态入口：墓碑（不得复活）+ 上一轮待裁决分歧（多回合继承）
            "status_context": status_context_section(manual_root="."),
    })
    if batch_note:
        body = body.rstrip() + "\n\n" + batch_note.strip() + "\n"
    return body


# --------------------------------------------------------------------------
# 素材台账（P0，2026-12-27）：判否硬排除 + 进料回执
# --------------------------------------------------------------------------

def _ledger_split(manifest, root="."):
    """按作者台账把“已否决”的素材从归并输入里剔掉。返回 (active, rejected, ledger)。"""
    try:
        from utils import material_ledger as ml
        rejected_sha = ml.rejected_hashes(root)
    except Exception as e:                                    # noqa: BLE001
        print("[stage1] WARN 素材台账读取失败（本轮按无否决继续）：%s" % (str(e)[:120],))
        return list(manifest), [], {}
    if not rejected_sha:
        return list(manifest), [], {}
    active, rejected = [], []
    for it in manifest:
        sha = str((it or {}).get("sha256") or "").strip().lower()
        if sha and sha in rejected_sha:
            rejected.append(it)
        else:
            active.append(it)
    return active, rejected, ml.load(root)


def _receipt_counts(items) -> dict:
    keys = ("pending", "dedup", "rejected", "throttled", "incremental", "meta",
            "unsupported", "failed", "not_run", "over_budget")
    out = {k: 0 for k in keys}
    for it in items or []:
        st = str(it.get("status") or "")
        out[st] = out.get(st, 0) + 1
    out["total"] = len(items or [])
    return out


def _build_receipt_items(*, materials_dir, scanned, removed, pending_paths,
                         throttled_paths, rejected_hashes, scan_report, ledger,
                         incremental_paths=()):
    """把“盘上所有候选”逐个归类。每份文件在回执里只出现一次。"""
    scanned = list(scanned or [])
    removed_sources = {str(it.get("source") or "") for it in (removed or [])}
    pending_norm = {str(Path(p).resolve()) for p in (pending_paths or [])}
    throttled_norm = {str(Path(p).resolve()) for p in (throttled_paths or [])}
    incremental_norm = {str(Path(p).resolve()) for p in (incremental_paths or [])}
    ledger_entries = (ledger or {}).get("entries") or {}
    items = []
    seen_sources = set()
    for it in scanned:
        src = str(it.get("source") or "")
        if src:
            seen_sources.add(src)
        sha = str(it.get("sha256") or "").strip().lower() or _safe_sha256_of(src)
        norm = str(Path(it.get("normalized")).resolve()) if it.get("normalized") else ""
        status, reason = "not_run", "未进入本轮任务"
        if sha and sha in (rejected_hashes or set()):
            e = ledger_entries.get(sha) if isinstance(ledger_entries, dict) else None
            status = "rejected"
            reason = "作者已否决：" + str((e or {}).get("reason") or "（未写理由）")
        elif src in removed_sources:
            status, reason = "dedup", "内容重复（已去重）"
        elif norm in incremental_norm:
            status, reason = "incremental", "已在上一轮并入（增量，不重读原文）"
        elif norm in throttled_norm:
            status, reason = "throttled", "已定稿（由 canon 承担，本轮不重读原文）"
        elif norm in pending_norm:
            status, reason = "pending", ""
        items.append({
            "name": it.get("rel") or _rel_posix(src, materials_dir),
            "source": src,
            "normalized": str(it.get("normalized") or ""),
            "sha256": sha,
            "words": it.get("words") or 0,
            "status": status,
            "reason": reason,
            "in_model": status == "pending",
        })
    for group, status, default_reason in (
        ("meta", "meta", "元文件（登记/说明/索引类，阶段 1 不读）"),
        ("unsupported", "unsupported", "类型不支持（阶段 1 只读 .md/.txt/.markdown/.docx）"),
        ("failed", "failed", "归一化失败"),
    ):
        for x in (scan_report or {}).get(group) or []:
            src = str(x.get("source") or "")
            if src and src in seen_sources:
                continue
            if src:
                seen_sources.add(src)
            items.append({
                "name": x.get("name") or _rel_posix(src, materials_dir),
                "source": src,
                "normalized": "",
                "sha256": _safe_sha256_of(src),
                "words": 0,
                "status": status,
                "reason": str(x.get("reason") or default_reason),
                "in_model": False,
            })
    return items


def _inline_budget(body):
    """按 inline_inputs 的同一口径估“输入文件”总字符数（含每个文件的头）。"""
    from utils.llm_client import INLINE_CHAR_LIMIT, extract_input_paths
    refs = extract_input_paths(body)
    total = 0
    for p, is_dir in refs:
        try:
            if is_dir:
                for f in sorted(Path(p).glob("*.md")):
                    total += len(read_text(f)) + len(str(f)) + 32
            else:
                total += len(read_text(Path(p))) + len(str(p)) + 32
        except Exception:                                     # noqa: BLE001
            continue
    return total, len(refs), INLINE_CHAR_LIMIT


def _file_content_sha(path) -> str:
    h = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return ""


def _active_sha_set(active) -> set:
    return {str((it or {}).get("sha256") or "").strip().lower()
            for it in (active or []) if str((it or {}).get("sha256") or "").strip()}


# ---- P2 加固：批次“旧条目必留”校验 -----------------------------------------

def _entry_base_name(value) -> str:
    try:
        from utils.setting_schema import base_name
        return str(base_name(str(value or ""))).strip().lower()
    except Exception:                                           # noqa: BLE001
        return str(value or "").strip().lower()


def _setting_identity_index(data) -> dict:
    """角色/世界条目的可核对身份：`(类别, 名字基名)` → 给人看的标签。"""
    out = {}
    if not isinstance(data, dict):
        return out
    for c in data.get("characters") or []:
        if not isinstance(c, dict):
            continue
        name = str(c.get("name") or "").strip()
        key = _entry_base_name(name) or _entry_base_name(c.get("id"))
        if key:
            out[("characters", key)] = "角色：" + (name or str(c.get("id") or key))
    world = data.get("world") if isinstance(data.get("world"), dict) else {}
    for cat in _WORLD_GROUPS:
        items = world.get(cat)
        if not isinstance(items, list):
            continue
        label = _WORLD_LABELS[cat]
        for it in items:
            if isinstance(it, str):
                name = it.strip()
                key = _entry_base_name(name)
                if key:
                    out[("world." + cat, key)] = label + "：" + name
                continue
            if not isinstance(it, dict):
                continue
            name = str(it.get("name") or "").strip()
            key = _entry_base_name(name) or _entry_base_name(it.get("id"))
            if key:
                out[("world." + cat, key)] = label + "：" + (
                    name or str(it.get("id") or key))
    return out


def _setting_list_counts(data) -> dict:
    out = {"plot_fragments": 0, "timeline": 0}
    if isinstance(data, dict):
        for key in out:
            val = data.get(key)
            if isinstance(val, list):
                out[key] = len(val)
    return out


def _retention_problems(refs, out_path) -> list:
    """本批输出是否弄丢了累计稿/canon 里的旧条目。返回可操作的句子。"""
    try:
        out_data = json.loads(read_text(out_path))
    except Exception as e:                                      # noqa: BLE001
        return ["本批输出读不出（%s），无法核对旧条目" % str(e)[:80]]
    out_index = _setting_identity_index(out_data)
    out_counts = _setting_list_counts(out_data)
    problems = []
    for label, path in refs or []:
        try:
            ref_data = json.loads(read_text(path))
        except Exception as e:                                  # noqa: BLE001
            problems.append("%s 读不出（%s），无法核对必留条目"
                            % (label, str(e)[:70]))
            continue
        missing = [lab for key, lab in _setting_identity_index(ref_data).items()
                   if key not in out_index]
        if missing:
            shown = "、".join(missing[:8])
            if len(missing) > 8:
                shown += " 等 %d 条" % len(missing)
            problems.append("%s 有 %d 个条目在本批输出里不见了：%s"
                            % (label, len(missing), shown))
        ref_counts = _setting_list_counts(ref_data)
        for key, cat in (("plot_fragments", "剧情碎片"),
                         ("timeline", "时间线")):
            if out_counts.get(key, 0) < ref_counts.get(key, 0):
                problems.append("%s 的%s从 %d 条降到 %d 条"
                                % (label, cat, ref_counts.get(key, 0),
                                   out_counts.get(key, 0)))
    return problems


def _retention_refs(base, canon) -> list:
    """当前这一批必须保留的旧条目来源；同一条路径只核对一次。"""
    out, seen = [], set()
    for label, path in (("上一批累计稿", base), ("canon 定稿", canon)):
        if not path:
            continue
        p = Path(path)
        if not p.exists():
            continue
        try:
            key = str(p.resolve())
        except OSError:
            key = str(p)
        if key in seen:
            continue
        seen.add(key)
        out.append((label, p))
    return out


def _batch_input_signature(body) -> str:
    """续跑键：完整任务正文 + 所有被引用输入文件的内容。

    任务正文带上模板、状态上下文、批次说明与路径，文件内容单独算 ——
    任一输入或提示词变化都会让旧批次缓存失效，不会拿旧结果蒙混。
    """
    from utils.llm_client import extract_input_paths
    h = hashlib.sha256()
    h.update(("stage1-batch-input-v%d\n" % STAGE1_BATCH_CACHE_VERSION).encode("utf-8"))
    try:
        ep = Path(STAGE1_BATCH_EPOCH)
        h.update(b"\nEPOCH:" + (ep.read_text(encoding="utf-8").strip()
                               if ep.exists() else "").encode("utf-8"))
    except OSError:
        pass
    h.update(str(body).encode("utf-8"))
    for p, is_dir in extract_input_paths(body):
        try:
            if is_dir:
                for f in sorted(Path(p).glob("*.md")):
                    h.update(b"\nD:" + str(f).encode("utf-8"))
                    h.update(_file_content_sha(f).encode("ascii"))
            else:
                h.update(b"\nF:" + str(p).encode("utf-8"))
                h.update(_file_content_sha(Path(p)).encode("ascii"))
        except Exception:                                       # noqa: BLE001
            h.update(b"\n?" + str(p).encode("utf-8"))
    return h.hexdigest()


def _batch_state_path(batch_no):
    return Path(STAGE1_BATCH_DIR) / ("batch_%02d_state.json" % int(batch_no))


def _load_batch_state(batch_no):
    p = _batch_state_path(batch_no)
    if not p.exists():
        return None
    try:
        data = json.loads(read_text(p))
        return data if isinstance(data, dict) else None
    except Exception:                                           # noqa: BLE001
        return None


def _save_batch_state(batch_no, sig, out) -> None:
    try:
        p = _batch_state_path(batch_no)
        p.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": STAGE1_BATCH_CACHE_VERSION,
            "batch": int(batch_no),
            "input_sig": sig,
            "output_sha256": _file_content_sha(out),
            "saved_at": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
        }
        p.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                     encoding="utf-8")
    except Exception as e:                                      # noqa: BLE001
        print("[stage1] WARN 批次续跑索引写入失败（不影响本次结果）：%s" % str(e)[:120])


def _delete_batch_state(batch_no) -> None:
    try:
        _batch_state_path(batch_no).unlink()
    except OSError:
        pass


def _clear_batch_resume_state() -> None:
    """整轮成功后清缓存：下一轮显式重归并/清理必须重新调模型。

    同时换一次 epoch 并让 epoch 进批次签名：即使某台机器上删缓存失败，
    旧 `batch_*_state.json` 的签名也对不上，不会被当成可续跑结果。
    """
    try:
        ep = Path(STAGE1_BATCH_EPOCH)
        ep.parent.mkdir(parents=True, exist_ok=True)
        ep.write_text(uuid.uuid4().hex + "\n", encoding="utf-8")
    except Exception as e:                                      # noqa: BLE001
        print("[stage1] WARN 批次 epoch 更新失败（旧续跑索引可能作废不了）：%s"
              % str(e)[:120])
    try:
        for p in Path(STAGE1_BATCH_DIR).glob("batch_*_state.json"):
            try:
                p.unlink()
            except OSError as e:
                print("[stage1] WARN 批次续跑索引删除失败（已用 epoch 作废）：%s: %s"
                      % (p.name, str(e)[:80]))
    except OSError as e:
        print("[stage1] WARN 批次续跑索引清理失败（已用 epoch 作废）：%s"
              % str(e)[:120])


def _batch_cache_reusable(batch_no, sig, out, refs):
    """返回 `(可复用, 原因列表)`；校验失败/掉了旧条目都不能复用。"""
    st = _load_batch_state(batch_no)
    if not st:
        return False, []
    if int(st.get("version") or 0) != STAGE1_BATCH_CACHE_VERSION:
        return False, ["续跑索引版本不符"]
    if int(st.get("batch") or 0) != int(batch_no):
        return False, ["续跑索引批次不符"]
    if str(st.get("input_sig") or "") != sig:
        return False, ["输入或提示词已变化"]
    if not Path(out).exists():
        return False, ["上次批次输出已不在"]
    if _file_content_sha(out) != str(st.get("output_sha256") or ""):
        return False, ["上次批次输出被改过"]
    ok, errors = validate_setting(out)
    if not ok:
        return False, ["上次批次输出校验失败：" + "; ".join(errors)]
    probs = _retention_problems(refs, out)
    if probs:
        return False, probs
    return True, []


def _load_stage_state(path=None):
    """读增量状态；没有/损坏返回 None（按全量跑，不拿坏状态跳过素材）。"""
    p = Path(path or STAGE1_STATE_PATH)
    if not p.exists():
        return None
    try:
        data = json.loads(read_text(p))
        return data if isinstance(data, dict) else None
    except Exception as e:                                    # noqa: BLE001
        print("[stage1] WARN 增量状态读取失败（本轮按全量）：%s" % str(e)[:120])
        return None


def _write_stage_state(active, extra_fp, run_id, setting_path, path=None) -> bool:
    """写“本轮已并入的内容 sha”。只该在设定集最终落盘后调用。

    只记内容 sha（不记路径）：改名/移动不丢，改内容自然成新 sha。
    写入失败只 WARN —— 状态是省钱的优化，不能让已经成功的设定集变失败。
    """
    p = Path(path or STAGE1_STATE_PATH)
    try:
        state = {
            "version": 1,
            "updated_at": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
            "run_id": run_id or "",
            "setting_sha256": _file_content_sha(setting_path),
            "extra_fp": list(extra_fp or []),
            "shas": sorted(_active_sha_set(active)),
        }
        write_text(p, json.dumps(state, ensure_ascii=False, indent=2) + "\n")
        return True
    except Exception as e:                                    # noqa: BLE001
        print("[stage1] WARN 增量状态写入失败（下次按全量）：%s" % str(e)[:140])
        return False


def _incremental_plan(state, active, rejected_hashes, extra_fp,
                      setting_path, setting_valid, prev_sig):
    """只处理新增、其余已并入时返回计划；任何不一致都退回全量（宁多不漏）。"""
    if not setting_valid:
        return None, "没有上一轮有效设定集"
    if not prev_sig:
        return None, "没有上一轮指纹（首跑或已清指纹，需全量归并）"
    if not state:
        return None, "没有上一轮增量状态"
    want_sha = _file_content_sha(setting_path)
    if not want_sha or str(state.get("setting_sha256") or "") != want_sha:
        return None, "设定集内容已被改动（与状态不一致）"
    old_extra = [str(x) for x in (state.get("extra_fp") or [])]
    now_extra = [str(x) for x in (extra_fp or [])]
    if old_extra != now_extra:
        return None, "碎片内容变了"
    prev = {str(x).strip().lower() for x in (state.get("shas") or []) if str(x).strip()}
    cur = _active_sha_set(active)
    rejected = {str(x).strip().lower() for x in (rejected_hashes or set())
                if str(x).strip()}
    new = cur - prev
    removed = prev - cur - rejected
    if removed:
        return None, "有素材被改动或删除（%d 个旧 sha 已不在活跃集里）" % len(removed)
    return {"new_shas": new, "unchanged_shas": cur & prev, "prev_shas": prev}, (
        "只读新增 %d 篇；已并入 %d 篇不重读" % (len(new), len(cur & prev)))


def _items_with_shas(active, shas):
    wanted = {str(x).strip().lower() for x in (shas or [])}
    return [it for it in (active or [])
            if str((it or {}).get("sha256") or "").strip().lower() in wanted]


def _items_for_paths(active, paths):
    wanted = {str(Path(p).resolve()) for p in (paths or []) if p}
    return [it for it in (active or [])
            if it.get("normalized")
            and str(Path(it.get("normalized")).resolve()) in wanted]


def _text_len(path) -> int:
    try:
        return len(read_text(path))
    except Exception:                                         # noqa: BLE001
        return 0


def _batch_note(index, has_more, base_input, canon_exists) -> str:
    """给多轮归并追加的指令；只写“怎么续写”，不碰 prompts/ 模板前缀。"""
    lines = [
        "## 分批归并说明（系统追加）",
        "",
        "- 本轮按素材量分批归并，这是第 %d 批。" % index,
    ]
    if base_input:
        lines.append(
            "- 上方列出的“上一轮/上一批累计稿”是本轮累计到现在的中间稿，"
            "不是作者新拍板，也不是 canon。请先读它，把本批素材合并进去。")
    else:
        lines.append("- 这是本轮第一批，还没有累计稿；请直接按本批素材生成完整设定集。")
    if canon_exists:
        lines.append(
            "- 上方如果还列有 canon 快照，canon 仍是作者已拍板的定稿；"
            "本批素材和累计稿都不能推翻它。")
    if has_more:
        lines.append(
            "- 后面还有批次：本批输出会作为下一批的累计稿。请写出完整设定集，不要只写本批片段。")
    else:
        lines.append("- 这是本批链的最后一轮；输出的完整设定集就是本轮最终候选。")
    lines += [
        "- 累计稿里本批没有提到的条目要保留，不要删除或改写。",
        "- 系统会核对本批输出是否保留累计稿 / canon 里已有的条目；漏条会被判失败。",
        "- 本批内遇到冲突时按原规则取更详细/更新的说法；裁不了就保留分歧并写 merge_note。",
        "- 输出写到上方 path_setting 指向的文件，内容是完整设定集。",
    ]
    return "\n".join(lines)


def _mark_batch_not_sent(receipt_items, current_items, later_items, reason):
    """预检失败（本批还没送模型）时，把本批和后续批次如实标出来。"""
    cur = {str(Path(it.get("normalized")).resolve()) for it in (current_items or [])
           if it.get("normalized")}
    nxt = {str(Path(it.get("normalized")).resolve()) for it in (later_items or [])
           if it.get("normalized")}
    for ri in receipt_items or []:
        if ri.get("status") not in ("pending",):
            continue
        norm = str(Path(ri.get("normalized")).resolve()) if ri.get("normalized") else ""
        if norm in cur:
            ri["status"] = "over_budget"
            ri["in_model"] = False
            ri["reason"] = reason
        elif norm in nxt:
            ri["status"] = "not_run"
            ri["in_model"] = False
            ri["reason"] = "前面批次未过内联上限，本批尚未送到模型"


def _mark_batch_failed(receipt_items, current_items, later_items, reason):
    """模型调用/校验失败时：本批已送到模型（保留 pending），后面的标 not_run。"""
    cur = {str(Path(it.get("normalized")).resolve()) for it in (current_items or [])
           if it.get("normalized")}
    nxt = {str(Path(it.get("normalized")).resolve()) for it in (later_items or [])
           if it.get("normalized")}
    for ri in receipt_items or []:
        if ri.get("status") not in ("pending",):
            continue
        norm = str(Path(ri.get("normalized")).resolve()) if ri.get("normalized") else ""
        if norm in cur:
            ri["reason"] = reason
        elif norm in nxt:
            ri["status"] = "not_run"
            ri["in_model"] = False
            ri["reason"] = "前面批次失败，本批尚未送到模型"


def _finalize_receipt(receipt, setting_path):
    """把“素材 → 设定条目”的覆盖关系补进回执；读不到设定集就说不可用。"""
    try:
        from utils import material_ledger as ml
        setting = json.loads(read_text(setting_path))
        items = receipt.get("items") or []
        covered, untraced, total = ml.coverage(setting, items)
        zero, zero_names, still, still_names = [], [], [], []
        for it in items:
            sha = str(it.get("sha256") or "")
            if not sha:
                continue
            n = int((covered.get(sha) or {}).get("count", 0) or 0)
            if it.get("status") == "pending" and n == 0:
                zero.append(sha)
                zero_names.append(it.get("name") or sha[:8])
            if it.get("status") == "rejected" and n > 0:
                still.append(sha)
                still_names.append(it.get("name") or sha[:8])
        receipt["output"] = {
            "available": True,
            "setting_entries": total,
            "untraced_entries": untraced,
            "coverage": covered,
            "zero_output": zero,
            "zero_output_names": zero_names,
            "rejected_still_referenced": still,
            "rejected_still_referenced_names": still_names,
        }
    except Exception as e:                                    # noqa: BLE001
        receipt["output"] = {"available": False,
                             "error": type(e).__name__ + ": " + str(e)[:200]}
    return receipt


def _write_receipt(receipt):
    try:
        from utils import material_ledger as ml
        ml.write_receipt(".", receipt)
    except Exception as e:                                    # noqa: BLE001
        print("[stage1] WARN 进料回执写盘失败（不阻断归并）：%s" % (str(e)[:140],))


def _engine_name(cfg) -> str:
    try:
        from utils.engine import resolve_engine
        return str(resolve_engine(cfg or {}) or "")
    except Exception:                                         # noqa: BLE001
        return ""


# --------------------------------------------------------------------------
# 原始碎片（--scraps）：确定性聚类 + LLM 提炼
# --------------------------------------------------------------------------

def prepare_scraps(scraps_dir=SCRAPS_DIR_DEFAULT, index_path=SCRAPS_INDEX):
    """扫描碎片并写索引。返回 (index, batches, warnings)。

    空目录/不存在都返回 (None, [], warnings)：调用方据此完全跳过碎片分支，
    保证 --with-scraps 对"没有碎片"的用户零影响。
    """
    index, warnings = collect_scraps(scraps_dir)
    if not index["stats"]["scrap_count"]:
        return None, [], warnings
    write_scraps_index(index, index_path)
    return index, index["inline_batches"], warnings


def build_scraps_task(index_path, scraps_dir, merge_path, batch=None, batches=None):
    """构建碎片提炼任务。

    单批：用“目录 + 下的 *.md”让 llm_client 整目录内联；
    多批：改用逐文件行（`- 碎片: <绝对路径>`），每批只内联本批文件——
    否则 llm_client 的 220000 字符上限会**静默丢文件**（只打 WARN，不报错）。
    """
    if batch:
        lines = ["- 碎片: %s" % Path(f).resolve() for f in batch["files"]]
        scrap_inputs = "\n".join(lines)
    else:
        scrap_inputs = "- 原始碎片目录: %s/ 下的 *.md" % Path(scraps_dir).resolve()
    _, body = load_template("stage1_scraps.md", {
        "path_index": Path(index_path).resolve(),
        "path_merge": Path(merge_path).resolve(),
        "scrap_inputs": scrap_inputs,
    })
    return body


def validate_scraps_merge(path):
    """校验碎片提炼结果。返回 (ok, errors)。"""
    try:
        data = json.loads(read_text(path))
    except Exception as e:
        return False, ["JSON 解析失败: %s" % e]
    if not isinstance(data, dict):
        return False, ["顶层不是 JSON 对象"]
    if not isinstance(data.get("points"), list):
        return False, ["缺少 points 数组"]
    for key in ("conflicts", "open_questions"):
        if key in data and not isinstance(data[key], list):
            return False, ["%s 必须是数组" % key]
    return True, []


def merge_scraps_batches(paths, out_path=SCRAPS_MERGE):
    """把多批提炼结果合并成一份（Python 侧确定性合并，不再调模型）。

    合并时重新编号 id，避免各批次模型都从 p001 开始导致重号。
    """
    merged = {"points": [], "conflicts": [], "open_questions": [], "batches": []}
    n = 0
    for p in paths:
        try:
            data = json.loads(read_text(p))
        except Exception as e:
            print("[WARN] 批次结果解析失败 %s: %s" % (p, e))
            continue
        merged["batches"].append({"file": str(p),
                                 "points": len(data.get("points") or [])})
        for pt in data.get("points") or []:
            if not isinstance(pt, dict):
                continue
            n += 1
            pt = dict(pt)
            pt["id"] = "p%03d" % n
            merged["points"].append(pt)
        merged["conflicts"].extend(x for x in (data.get("conflicts") or []) if x)
        merged["open_questions"].extend(x for x in (data.get("open_questions") or []) if x)
    write_text(out_path, json.dumps(merged, ensure_ascii=False, indent=2))
    return merged, out_path


def run_scraps_merge(client, task_dir, index_path, scraps_dir, batches,
                     merge_path=SCRAPS_MERGE, cost=None, run_id=None):
    """跑碎片提炼（可能多批）。返回 (ok, msg, merge_path or None)。"""
    multi = len(batches) > 1
    batch_paths = []
    for i, batch in enumerate(batches, 1):
        name = ("stage1_scraps_b%02d.md" % i) if multi else "stage1_scraps.md"
        out = ("data/setting/scraps_merge_b%02d.json" % i) if multi else merge_path
        task = client.write_task(task_dir, name,
                                 build_scraps_task(index_path, scraps_dir, out,
                                                   batch=batch if multi else None))
        print("[stage1] 碎片提炼%s → %s"
              % (("（第 %d/%d 批，%d 个碎片）" % (i, len(batches), len(batch["files"])))
                 if multi else "", task))
        result = client.run_task(task)
        if cost and run_id:
            cost.charge_cost(run_id, 1, 0, result)
        if result["exit_code"] != 0:
            return False, "碎片提炼子会话失败（第 %d 批）" % i, None
        if not Path(out).exists():
            return False, "碎片提炼未产出结果文件：%s" % out, None
        ok, errors = validate_scraps_merge(out)
        if not ok:
            return False, "碎片提炼结果校验失败（第 %d 批）: %s" % (i, "; ".join(errors)), None
        batch_paths.append(out)

    if multi:
        merged, merged_path = merge_scraps_batches(batch_paths, merge_path)
        print("[stage1] 碎片提炼合并 %d 批 → %d 个信息点 → %s"
              % (len(batch_paths), len(merged["points"]), merged_path))
    else:
        merged_path = batch_paths[0]
    return True, "碎片提炼完成（%d 批）" % len(batch_paths), merged_path


def validate_setting(path):
    """校验 setting.json 四顶层键。返回 (ok, errors)。"""
    try:
        data = json.loads(read_text(path))
    except Exception as e:
        return False, [f"JSON 解析失败: {e}"]
    missing = [k for k in ("characters", "world", "plot_fragments", "timeline") if k not in data]
    if missing:
        return False, [f"缺少顶层键: {missing}"]
    if not isinstance(data.get("characters"), list) or len(data["characters"]) == 0:
        return False, ["characters 为空"]
    return True, []


def _run_setting_batches(*, client, task_dir, proj, normalized_dir,
                         pending_items, extra_inputs, canon_path,
                         setting_path, base_path, incremental,
                         receipt, receipt_items, cost, run_id):
    """把待归并素材按内联预算分批送模型；全部成功才替换 setting_path。

    返回 (ok, msg, info)。失败时旧设定集不动；回执里“已送/未送”按批如实标。
    """
    from utils.llm_client import INLINE_CHAR_LIMIT
    from utils import error_contract

    remaining = list(pending_items or [])
    if not remaining:
        return False, "没有可分批的待归并素材", {
            "batches": 0, "incremental": bool(incremental)}

    batch_dir = Path(STAGE1_BATCH_DIR)
    batch_dir.mkdir(parents=True, exist_ok=True)
    task_dir = Path(task_dir)
    task_dir.mkdir(parents=True, exist_ok=True)
    canon = Path(canon_path)
    base = Path(base_path) if base_path else None
    out_setting = Path(setting_path)
    max_inline = 0
    max_refs = 0
    sizes = []
    last_out = None
    receipt["incremental"] = bool(incremental)
    receipt["resumed_batches"] = int(receipt.get("resumed_batches") or 0)
    receipt["resumed_items"] = int(receipt.get("resumed_items") or 0)

    while remaining:
        batch_no = len(sizes) + 1
        # 预算粗选：先把累计稿/ canon / 碎片等“每批固定输入”扣掉，
        # 再贪心塞本批素材；实际值仍由 _inline_budget 复核（宁少勿漏）。
        fixed = 12000
        if base is not None:
            fixed += _text_len(base) + 500
        if canon.exists():
            fixed += _text_len(canon) + 500
        if batch_no == 1:
            for p in extra_inputs or []:
                fixed += _text_len(p) + 500
        available = max(0, INLINE_CHAR_LIMIT - fixed)
        k, used = 0, 0
        for it in remaining:
            n = _text_len((it or {}).get("normalized")) + 900
            if k and used + n > available:
                break
            used += n
            k += 1
        k = max(1, k)

        while True:
            current = remaining[:k]
            later = remaining[k:]
            batch_manifest = batch_dir / ("batch_%02d_manifest.json" % batch_no)
            _write_manifest(current, [], batch_manifest, None)
            out = batch_dir / ("batch_%02d.json" % batch_no)
            batch_extra = list(extra_inputs or []) if batch_no == 1 else []
            body = build_setting_task(
                proj, batch_manifest, normalized_dir,
                extra_inputs=batch_extra,
                canon_path=canon,
                setting_path=out,
                manifest=None,
                pending_override=[it.get("normalized") for it in current],
                base_input=base,
                batch_note=_batch_note(batch_no, bool(later), base, canon.exists()),
            )
            inline_chars, inline_refs, inline_limit = _inline_budget(body)
            if inline_chars <= inline_limit:
                break
            if k > 1:
                k -= 1
                continue
            reason = ("第 %d 批只有 1 篇素材，加上累计稿/ canon / 指令后约 %d 字，"
                      "仍超过单次内联上限 %d 字（会静默少给模型输入）；"
                      "请拆分这篇素材或减少单篇体积" % (batch_no, inline_chars, inline_limit))
            _mark_batch_not_sent(receipt_items, current, later, reason)
            receipt["batches"] = len(sizes)
            receipt["inline_chars"] = inline_chars
            receipt["inline_refs"] = inline_refs
            receipt["inline_limit"] = inline_limit
            receipt["batch_sizes"] = list(sizes)
            return False, reason, {
                "batches": len(sizes), "failed_batch": batch_no,
                "incremental": bool(incremental), "precheck": True,
                "inline_chars": inline_chars}

        max_inline = max(max_inline, inline_chars)
        max_refs = max(max_refs, inline_refs)
        refs = _retention_refs(base, canon if canon.exists() else None)
        sig = _batch_input_signature(body)
        reused_ok, cache_why = _batch_cache_reusable(batch_no, sig, out, refs)
        cstate = "ok"
        if reused_ok:
            print("[stage1] 分批续跑：第 %d 批复用上次已完成结果（%d 篇，未再调用模型）"
                  % (batch_no, len(current)))
            receipt["resumed_batches"] += 1
            receipt["resumed_items"] += len(current)
        else:
            if cache_why:
                print("[stage1] 第 %d 批续跑缓存不可用（%s），重跑本批"
                      % (batch_no, "；".join(cache_why)[:180]))
            _delete_batch_state(batch_no)
            try:
                if out.exists():
                    out.unlink()
            except OSError:
                pass
            name = "stage1_setting_b%02d.md" % batch_no
            print("[stage1] 分批归并第 %d 批：%d 篇，内联约 %d 字（上限 %d）%s"
                  % (batch_no, len(current), inline_chars, inline_limit,
                     "，后续还有" if later else "，最后一批"))
            task = client.write_task(task_dir, name, body)
            try:
                result = client.run_task(task)
            except Exception as e:                            # noqa: BLE001
                why = "第 %d 批调用异常：%s: %s" % (batch_no, type(e).__name__, e)
                _mark_batch_failed(receipt_items, current, later, why)
                receipt["batches"] = len(sizes)
                receipt["inline_chars"] = max_inline
                receipt["inline_refs"] = max_refs
                receipt["inline_limit"] = inline_limit
                receipt["batch_sizes"] = list(sizes)
                return False, why, {"batches": len(sizes), "failed_batch": batch_no,
                                    "incremental": bool(incremental)}
            if cost and run_id:
                cstate = cost.charge_cost(run_id, 1, 0, result)
            if (not isinstance(result, dict)) or result.get("exit_code") != 0:
                why = "第 %d 批归并子会话失败：%s" % (
                    batch_no,
                    error_contract.describe(result if isinstance(result, dict) else {}))
                _mark_batch_failed(receipt_items, current, later, why)
                receipt["batches"] = len(sizes)
                receipt["inline_chars"] = max_inline
                receipt["inline_refs"] = max_refs
                receipt["inline_limit"] = inline_limit
                receipt["batch_sizes"] = list(sizes)
                return False, why, {"batches": len(sizes), "failed_batch": batch_no,
                                    "incremental": bool(incremental)}
        ok, errors = validate_setting(out)
        if not ok:
            why = "第 %d 批设定集校验失败：%s" % (batch_no, "; ".join(errors))
            _mark_batch_failed(receipt_items, current, later, why)
            receipt["batches"] = len(sizes)
            receipt["inline_chars"] = max_inline
            receipt["inline_refs"] = max_refs
            receipt["inline_limit"] = inline_limit
            receipt["batch_sizes"] = list(sizes)
            return False, why, {"batches": len(sizes), "failed_batch": batch_no,
                                "incremental": bool(incremental)}
        probs = _retention_problems(refs, out)
        if probs:
            why = "第 %d 批旧条目未保留：%s" % (batch_no, "；".join(probs))
            _mark_batch_failed(receipt_items, current, later, why)
            receipt["batches"] = len(sizes)
            receipt["inline_chars"] = max_inline
            receipt["inline_refs"] = max_refs
            receipt["inline_limit"] = inline_limit
            receipt["batch_sizes"] = list(sizes)
            return False, why, {"batches": len(sizes), "failed_batch": batch_no,
                                "incremental": bool(incremental)}
        if not reused_ok:
            _save_batch_state(batch_no, sig, out)
            if cstate == "pause":
                from utils.cost_tracker import pause_detail
                _detail = pause_detail(cost, run_id)
                why = ("第 %d 批后熔断暂停（%s）：%s" %
                       (batch_no, _detail.get("reason"), _detail.get("message")))
                _mark_batch_failed(receipt_items, current, later, why)
                receipt["batches"] = len(sizes)
                receipt["inline_chars"] = max_inline
                receipt["inline_refs"] = max_refs
                receipt["inline_limit"] = inline_limit
                receipt["batch_sizes"] = list(sizes)
                return False, why, {"batches": len(sizes), "failed_batch": batch_no,
                                    "incremental": bool(incremental)}
        sizes.append(len(current))
        receipt["batches"] = len(sizes)
        last_out = out
        base = out
        remaining = later

    # 全部批次跑完才替换正式设定集（旧文件在失败时保持原样）。
    tmp = out_setting.with_name(out_setting.name + ".batch.tmp")
    try:
        tmp.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(last_out, tmp)
        tmp.replace(out_setting)
    except Exception as e:                                    # noqa: BLE001
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        return False, "分批结果落盘失败：%s: %s" % (type(e).__name__, e), {
            "batches": len(sizes), "incremental": bool(incremental)}

    receipt["batches"] = len(sizes)
    receipt["batch_sizes"] = list(sizes)
    receipt["inline_chars"] = max_inline
    receipt["inline_refs"] = max_refs
    receipt["inline_limit"] = inline_limit
    print("[stage1] 分批归并完成：%d 批（%s），最终设定集 → %s"
          % (len(sizes), "、".join(str(x) for x in sizes), out_setting))
    return True, "", {"batches": len(sizes), "incremental": bool(incremental),
                      "inline_chars": max_inline, "batch_sizes": list(sizes)}


def run_stage(cfg, proj, progress, db, cost, client=None, task_dir=None, run_id=None,
              with_scraps=None, cleanup=False):
    """阶段1 主流程。

    with_scraps: None=按配置（proj.materials.use_scraps，默认 True）；True/False 强制。
    强制 True 但目录为空时自动退化为无碎片流程，不报错。

    cleanup=True（P2 加固）：作者点了“重新归并清理”。强制全量、不把当前
    canon 放进提示词（提示词里用一条不存在的路径，真实 canon 等成功后才
    按新设定重冻）；已写进设定集/ canon 的已否决素材因此可以消失。失败时
    旧设定集与旧 canon 都不动。
    """
    client = client or make_client(cfg, "architect")
    task_dir = task_dir or "data/state/tasks"
    mats_cfg = proj.get("materials", {}) or {}
    materials_dir = mats_cfg.get("dir", "materials/raw")
    scraps_dir = mats_cfg.get("scraps_dir", SCRAPS_DIR_DEFAULT)
    if with_scraps is None:
        with_scraps = bool(mats_cfg.get("use_scraps", True))
    manifest_path = Path("data/setting/materials_manifest.json")
    normalized_dir = "data/setting/normalized"
    setting_path = Path("data/setting/setting.json")
    prompt_canon = STAGE1_CLEANUP_NO_CANON if cleanup else "data/setting/canon.json"

    # ---- 原始碎片（确定性部分，先跑；不参与 materials/raw 归一化）----
    scraps_index, scraps_batches, scraps_merge_path = None, [], None
    if with_scraps:
        scraps_index, scraps_batches, warnings = prepare_scraps(scraps_dir, SCRAPS_INDEX)
        for w in warnings:
            print("[stage1] [碎片] %s" % w)
        if scraps_index:
            st = scraps_index["stats"]
            print("[stage1] 碎片 %d 个 → %d 簇（合并簇 %d）/%d 前瞻备忘 → %s"
                  % (st["scrap_count"], st["cluster_count"], st["merged_cluster_count"],
                     st["lookahead_count"], SCRAPS_INDEX))
        else:
            print("[stage1] 未发现原始碎片（%s），按无碎片流程继续" % scraps_dir)

    scan_report = {}
    manifest = scan_materials(materials_dir, normalized_dir, report=scan_report)
    if not manifest and not scraps_index:
        # 允许无新素材但已有设定集的场景（重跑设定阶段）
        if setting_path.exists():
            ok, errors = validate_setting(setting_path)
            if ok:
                progress.mark_stage_done(1)
                _clear_batch_resume_state()
                print("[stage1] 无新素材，复用已有设定集")
                return True, "stage1 跳过（无素材，复用设定集）"
        progress.set_stage(1, "failed", error="materials/raw 无素材且无既有设定集")
        return False, "stage1 失败：materials/raw 为空"
    if not manifest and scraps_index:
        print("[stage1] materials/raw 无素材卡，仅用原始碎片归并设定集"
              "（建议之后把碎片提炼进 materials/raw/ 再重跑）")

    scanned_manifest = list(manifest)
    manifest, removed = dedup(manifest)
    # 碎片内容指纹一并计入：改碎片 → 指纹变 → 触发重归并
    extra_fp = [scraps_index["content_fingerprint"]] if scraps_index else []

    # ---- 素材台账（P0）：作者否决的素材不再进归并输入 ----
    active, rejected_items, ledger = _ledger_split(manifest)
    rejected_hashes = {str(it.get("sha256") or "").strip().lower()
                       for it in rejected_items if it.get("sha256")}
    pending_paths, throttled_paths, pending_note = _pending_material_paths_detail(
        normalized_dir, str(setting_path), prompt_canon, manifest=active)
    print("[stage1] 进料节流：" + pending_note)
    receipt_items = _build_receipt_items(
        materials_dir=materials_dir, scanned=scanned_manifest, removed=removed,
        pending_paths=pending_paths, throttled_paths=throttled_paths,
        rejected_hashes=rejected_hashes, scan_report=scan_report, ledger=ledger)
    receipt = {
        "version": 1,
        "generated_at": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
        "run_id": run_id or "",
        "engine": _engine_name(cfg),
        "materials_dir": str(materials_dir),
        "ok": False, "error": "", "reused": False,
        "cleanup": bool(cleanup),
        "resumed_batches": 0, "resumed_items": 0,
        "items": receipt_items,
        "counts": _receipt_counts(receipt_items),
    }

    sig = manifest_fingerprint(active, extra_fingerprints=extra_fp)
    prev_sig = _load_prev_fingerprint(manifest_path)
    setting_valid = setting_path.exists() and validate_setting(setting_path)[0]

    if not active and rejected_items:
        err = ("素材全部被作者判否（%d 篇），没有可归并素材；本次未调用模型，设定集未改动"
               % len(rejected_items))
        receipt["error"] = err
        receipt["counts"] = _receipt_counts(receipt_items)
        _write_receipt(receipt)
        progress.set_stage(1, "failed", error=err)
        print("[stage1] " + err)
        return False, "stage1 失败：" + err

    if setting_valid and sig == prev_sig and not cleanup:
        # 素材无实质变化 → 复用设定集（此前会无条件复用，新素材进不了 setting.json）
        receipt["reused"] = True
        receipt["reuse_reason"] = "素材没有实质变化，沿用上一轮设定集"
        receipt["mode"] = "reuse"
        receipt["incremental"] = False
        receipt["batches"] = 0
        receipt["ok"] = True
        _write_manifest(active, removed, manifest_path, sig)
        _write_stage_state(active, extra_fp, run_id, setting_path)
        _finalize_receipt(receipt, setting_path)
        _write_receipt(receipt)
        progress.mark_stage_done(1)
        _clear_batch_resume_state()
        print(f"[stage1] 素材归一化 {len(active)} 条（去重 {len(removed)} 条"
              + (f"、否决 {len(rejected_items)} 条" if rejected_items else "")
              + "），素材无变化，复用设定集")
        return True, "stage1 完成（素材无变化，复用设定集）"
    if cleanup:
        print("[stage1] 清理重归并：强制全量，本轮不把 canon 快照放进提示词")
    elif setting_valid:
        print(f"[stage1] 素材有变化（指纹不一致），重新归并设定集")

    # ---- P2：增量判断（只新增时，把旧设定当累计稿；其余都退回全量）----
    if cleanup:
        inc_plan, inc_why = None, "清理重归并：按当前未否决素材全量重读，不用旧 canon 快照"
    else:
        state = _load_stage_state()
        inc_plan, inc_why = _incremental_plan(
            state, active, rejected_hashes, extra_fp, setting_path, setting_valid, prev_sig)
    print("[stage1] 增量判断：" + inc_why)
    incremental_mode = False
    incremental_items = []
    if inc_plan is not None:
        new_items = _items_with_shas(active, inc_plan["new_shas"])
        unchanged_items = _items_with_shas(active, inc_plan["unchanged_shas"])
        unchanged_paths = [Path(it.get("normalized")) for it in unchanged_items
                           if it.get("normalized")]
        if not new_items:
            receipt_items = _build_receipt_items(
                materials_dir=materials_dir, scanned=scanned_manifest, removed=removed,
                pending_paths=[], throttled_paths=[],
                rejected_hashes=rejected_hashes, scan_report=scan_report, ledger=ledger,
                incremental_paths=unchanged_paths)
            receipt["items"] = receipt_items
            receipt["counts"] = _receipt_counts(receipt_items)
            receipt["reused"] = True
            receipt["reuse_reason"] = ("没有新增素材；已并入的素材保持原样，"
                                       "本次未调用模型")
            receipt["mode"] = "incremental-noop"
            receipt["incremental"] = True
            receipt["batches"] = 0
            receipt["ok"] = True
            _write_manifest(active, removed, manifest_path, sig)
            _write_stage_state(active, extra_fp, run_id, setting_path)
            _finalize_receipt(receipt, setting_path)
            _write_receipt(receipt)
            progress.mark_stage_done(1)
            _clear_batch_resume_state()
            print("[stage1] 增量：没有新增素材（%d 篇已并入），未调用模型" % len(active))
            return True, "stage1 完成（增量：无新增素材，未调用模型）"
        incremental_mode = True
        incremental_items = new_items
        pending_paths = [Path(it.get("normalized")) for it in new_items
                         if it.get("normalized")]
        throttled_paths = []
        receipt_items = _build_receipt_items(
            materials_dir=materials_dir, scanned=scanned_manifest, removed=removed,
            pending_paths=pending_paths, throttled_paths=[],
            rejected_hashes=rejected_hashes, scan_report=scan_report, ledger=ledger,
            incremental_paths=unchanged_paths)
        receipt["items"] = receipt_items
        receipt["counts"] = _receipt_counts(receipt_items)
        receipt["mode"] = "incremental"
        receipt["incremental"] = True
        print("[stage1] 增量：只读新增 %d 篇；已并入 %d 篇不重读"
              % (len(new_items), len(unchanged_items)))
    else:
        receipt["mode"] = "full"
        receipt["incremental"] = False

    # ---- 碎片提炼（LLM）：结果作为额外输入喂给归并任务 ----
    extra_inputs = []
    if incremental_mode:
        if scraps_index:
            print("[stage1] 增量：碎片内容未变，已由累计稿承载，本轮不重复提炼")
    elif scraps_index and scraps_batches:
        ok_s, msg_s, scraps_merge_path = run_scraps_merge(
            client, task_dir, SCRAPS_INDEX, scraps_dir, scraps_batches,
            merge_path=SCRAPS_MERGE, cost=cost, run_id=run_id)
        print("[stage1] %s" % msg_s)
        if not ok_s:
            receipt["error"] = msg_s
            receipt["counts"] = _receipt_counts(receipt_items)
            _write_receipt(receipt)
            progress.set_stage(1, "failed", error=msg_s)
            return False, "stage1 碎片提炼失败: " + msg_s
        if scraps_merge_path and Path(scraps_merge_path).exists():
            extra_inputs.append(scraps_merge_path)
            try:
                merged = json.loads(read_text(scraps_merge_path))
                oq = merged.get("open_questions") or []
                if oq:
                    print("[stage1] 碎片遗留 %d 条待定事项（不当作既成事实）" % len(oq))
            except Exception:
                pass

    if incremental_mode:
        ok_b, msg_b, _info_b = _run_setting_batches(
            client=client, task_dir=task_dir, proj=proj,
            normalized_dir=normalized_dir, pending_items=incremental_items,
            extra_inputs=[], canon_path=prompt_canon,
            setting_path=setting_path, base_path=setting_path,
            incremental=True, receipt=receipt, receipt_items=receipt_items,
            cost=cost, run_id=run_id)
        if not ok_b:
            receipt["error"] = msg_b
            receipt["counts"] = _receipt_counts(receipt_items)
            _write_receipt(receipt)
            progress.set_stage(1, "failed", error=msg_b)
            print("[stage1] " + msg_b)
            return False, "stage1 增量失败：" + msg_b
    else:
        preview_manifest = Path(task_dir) / "stage1_materials_preview.json"
        Path(task_dir).mkdir(parents=True, exist_ok=True)
        _write_manifest(active, removed, preview_manifest, sig)
        body = build_setting_task(proj, preview_manifest, normalized_dir,
                                  extra_inputs=extra_inputs, manifest=active,
                                  canon_path=prompt_canon)
        inline_chars, inline_refs, inline_limit = _inline_budget(body)
        receipt["inline_chars"] = inline_chars
        receipt["inline_limit"] = inline_limit
        receipt["inline_refs"] = inline_refs
        if inline_chars > inline_limit:
            pending_items = _items_for_paths(active, pending_paths)
            if len(pending_items) != len(pending_paths):
                print("[stage1] WARN 待归并清单映射数不一致：%d/%d，按清单条目继续"
                      % (len(pending_items), len(pending_paths)))
            if not pending_items:
                err = ("待归并输入约 %d 字，超过单次内联上限 %d 字，"
                       "且没有可按文件分批的待归并素材（可能是碎片/canon 过大）；"
                       "本次未调用模型" % (inline_chars, inline_limit))
                receipt["error"] = err
                receipt["counts"] = _receipt_counts(receipt_items)
                _write_receipt(receipt)
                progress.set_stage(1, "failed", error=err)
                print("[stage1] " + err)
                return False, "stage1 失败：" + err
            ok_b, msg_b, _info_b = _run_setting_batches(
                client=client, task_dir=task_dir, proj=proj,
                normalized_dir=normalized_dir, pending_items=pending_items,
                extra_inputs=extra_inputs, canon_path=prompt_canon,
                setting_path=setting_path, base_path=None,
                incremental=False, receipt=receipt, receipt_items=receipt_items,
                cost=cost, run_id=run_id)
            if not ok_b:
                receipt["error"] = msg_b
                receipt["counts"] = _receipt_counts(receipt_items)
                _write_receipt(receipt)
                progress.set_stage(1, "failed", error=msg_b)
                print("[stage1] " + msg_b)
                return False, "stage1 失败：" + msg_b
        else:
            receipt["batches"] = 1
            task = client.write_task(task_dir, "stage1_setting.md", body)
            result = client.run_task(task)
            if cost and run_id:
                cost.charge_cost(run_id, 1, 0, result)
            if result["exit_code"] != 0:
                # 失败原因带出来（2026-11-03 错误契约）：旧版只写"子会话退出码非零"，
                # llm_client 抓到的 stderr 报文整条丢掉 —— 排障只能猜。
                from utils import error_contract
                _why = error_contract.describe(result)
                receipt["error"] = _why
                receipt["counts"] = _receipt_counts(receipt_items)
                _write_receipt(receipt)
                progress.set_stage(1, "failed", error=_why)
                return False, "stage1 归并子会话失败：" + _why
            ok, errors = validate_setting(setting_path)
            if not ok:
                receipt["error"] = "; ".join(errors)
                receipt["counts"] = _receipt_counts(receipt_items)
                _write_receipt(receipt)
                progress.set_stage(1, "failed", error="; ".join(errors))
                return False, "stage1 设定集校验失败: " + "; ".join(errors)

    # ---- 方案 C：设定集与大纲的重合度（2026-10-19）----
    # 判据：拿用户自己写的 user_outline **反查**设定集里的每个专名。
    # 为什么必须在归并之后：归并产物是后续所有阶段的输入，判它才有意义。
    # 为什么默认 warn 而不是 block：阈值是启发式（大纲可能写得很抽象，不点名），
    #   硬拦会把正常流程卡死；warn 会打印横幅 + 落盘报告 + 挂 progress warning，
    #   **可见**但不改行为。确认口径后把 gates.setting_coherence 改成 block 即硬拦。
    coh_warnings = []
    coh_report = None
    try:
        from utils import coherence as coh
        gates = (cfg or {}).get("gates", {}) or {}
        # YAML 1.1 陷阱（2026-11-04）：裸写 `setting_coherence: off` 会被解析成
        # 布尔 False，`str(False).lower()` = "false" ≠ "off" → 用户写了关，程序照开。
        _coh_mode = gates.get("setting_coherence", "warn")
        coh_report = coh.evaluate(
            json.loads(read_text(setting_path)),
            ((proj.get("book") or {}).get("user_outline") or "").strip(),
            mode="off" if _coh_mode is False else str(_coh_mode).lower(),
            min_ratio=float(gates.get("setting_coherence_min_ratio", 0.15)),
        )
        coh.write_report(coh_report)
        line = coh.summary_line(coh_report)
        if coh_report["verdict"] in ("warn", "block"):
            print("[stage1] " + "=" * 58)
            print("[stage1] [coherence] " + line)
            for r in coh_report.get("reasons") or []:
                print("[stage1]   · " + r)
            print("[stage1]   报告 → " + coh.REPORT_PATH)
            print("[stage1] " + "=" * 58)
            coh_warnings.append(line)
        else:
            print("[stage1] " + line)
    except Exception as e:                                    # noqa: BLE001
        print("[stage1] WARN 重合度检查失败（不阻断归并）：%s: %s"
              % (type(e).__name__, e))
    if coh_report and coh_report.get("verdict") == "block":
        receipt["error"] = "设定集与大纲不配套：" + "；".join(coh_report.get("reasons") or [])
        receipt["counts"] = _receipt_counts(receipt_items)
        _write_receipt(receipt)
        progress.set_stage(1, "failed",
                           error="设定集与大纲不配套：" + "；".join(coh_report.get("reasons") or []))
        return False, ("stage1 失败：设定集与大纲不配套（多半是素材卡换错了书）—— 见 "
                       + coh.REPORT_PATH)

    # ---- A3：素材库状态化（确定性、零 token）----
    # 给条目打 status（adopted/uncertain/rejected）、把素材分歧分级列出、
    # 让墓碑生效。任何一步失败都**不阻断归并**（状态是增强，不是前置）。
    a3_warnings = list(coh_warnings)
    try:
        from utils import material_state as mstate
        # 先读**上一轮**结论：既用于提示词继承（build_setting_task 里已读），
        # 也用于“待裁决分歧应随回合单调下降”的护栏 —— 必须在本轮 write_audit 之前读。
        prev_audit = mstate.load_audit()
        report = mstate.audit(str(setting_path), materials_dir)
        if report["checked"]:
            marked = mstate.apply_status(json.loads(read_text(setting_path)), report)
            write_text(setting_path, json.dumps(marked, ensure_ascii=False, indent=2) + "\n")
            mstate.write_audit(report)
            c = report["counts"]
            print(f"[stage1] 状态标注：adopted {c['adopted']} / uncertain {c['uncertain']}"
                  f" / rejected {c['rejected']}；审计报告 → {mstate.AUDIT_PATH}")
            rev = report["review_conflicts"]
            if rev:
                print("[stage1] " + "=" * 58)
                print(f"[stage1] ⚠️ {len(rev)} 处素材分歧**机器裁不了**，需你裁决：")
                for it in rev[:10]:
                    vals = "  vs  ".join(
                        v["value"][:26] + "[" + v["file"] + "]" for v in it["values"])
                    print(f"[stage1]   · {it['name']} / {it['field']}：{vals}")
                if len(rev) > 10:
                    print(f"[stage1]   …另有 {len(rev) - 10} 处，见 {mstate.AUDIT_PATH}")
                print("[stage1]   （目标是个位数；裁决后把不要的登记墓碑："
                      "python scripts/material_review.py --reject \"名字\" --reason \"…\"）")
                print("[stage1] " + "=" * 58)
            if report["tombstones"]:
                print(f"[stage1] 墓碑 {len(report['tombstones'])} 条生效（不得复活）："
                      + "、".join(report["tombstones"][:10]))

            # 多回合收敛护栏（开工单 §四.c）：冲突清单应随回合**单调下降**。
            # 回升说明素材被改坏、或墓碑/上一轮审计文件丢了 —— 那等于状态没继承。
            if prev_audit:
                pn = len(prev_audit.get("review_conflicts") or [])
                if len(rev) > pn:
                    w = (f"待裁决分歧由上一轮 {pn} 处回升到 {len(rev)} 处"
                         "（应单调下降）—— 检查素材是否被改坏，或 "
                         f"{mstate.AUDIT_PATH} / tombstones.json 是否丢失")
                    print("[stage1] ⚠️ " + w)
                    a3_warnings.append(w)
        else:
            print(f"[stage1] WARN 状态审计未生效：{report['reason']}")
    except Exception as e:                                    # noqa: BLE001
        print(f"[stage1] WARN 状态审计失败（不阻断归并）：{type(e).__name__}: {e}")

    # ---- B4：canon 新鲜度 —— **只在上一轮已审批冻结过**时才在本轮重冻 ----
    # 首轮没有 canon 就**不造**：定稿必须走审批（approve.py --stage 1），
    # 自动冻结会把“机器归并结果”冒充成“人工定稿”。
    try:
        from utils import material_state as mstate
        if Path(mstate.CANON_PATH).exists():
            stale, why, _det = mstate.canon_stale()
            ok, msg, changes = mstate.recanon(str(setting_path))
            if ok:
                print("[stage1] " + msg)
                for c in (changes.get("changed") or [])[:8]:
                    print("[stage1]   变更字段：%s（%s）" % (c["key"], "、".join(c["fields"])))
                for k in (changes.get("added") or [])[:8]:
                    print("[stage1]   新增条目：%s" % k)
                for k in (changes.get("removed") or [])[:8]:
                    print("[stage1]   移除条目：%s" % k)
                if stale:
                    print("[stage1]   触发原因：" + why)
            else:
                print("[stage1] WARN canon 重冻失败（不阻断归并）：" + msg)
    except Exception as e:                                    # noqa: BLE001
        print("[stage1] WARN canon 新鲜度检查失败（不阻断归并）：%s: %s"
              % (type(e).__name__, e))

    # 设定集就绪 → 生成设定库引用索引（materials/vault_links.md）
    vault_links = proj.get("vault", {}).get("vault_links", "materials/vault_links.md")
    try:
        from build_vault_links import build_vault_links
        total, srcs = build_vault_links(setting_path, vault_links)
        print(f"[stage1] 设定库引用索引生成: {total} 条目 / {srcs} 素材 → {vault_links}")
    except Exception as e:
        print(f"[WARN] vault_links 生成失败（不影响归并结果）: {e}")

    try:
        _write_manifest(active, removed, manifest_path, sig)
    except Exception as e:                                    # noqa: BLE001
        print("[stage1] WARN 素材清单写入失败（下次会全量重跑）：%s: %s"
              % (type(e).__name__, e))
    _write_stage_state(active, extra_fp, run_id, setting_path)
    receipt["ok"] = True
    receipt["error"] = ""
    _finalize_receipt(receipt, setting_path)
    _write_receipt(receipt)
    _clear_batch_resume_state()
    out = receipt.get("output") or {}
    if out.get("available"):
        c = receipt.get("counts") or {}
        print("[stage1] 进料回执：进模型 %d 篇 · 跳过 %d 篇 · 未进设定集 %d 篇 → %s"
              % (c.get("pending", 0),
                 int(c.get("total", 0)) - int(c.get("pending", 0)),
                 len(out.get("zero_output") or []),
                 "data/setting/stage1_receipt.json"))

    if a3_warnings:
        progress.set_stage(1, "done", warning="；".join(a3_warnings))
    else:
        progress.mark_stage_done(1)
    print(f"[stage1] 素材归一化 {len(active)} 条（去重 {len(removed)} 条"
          + (f"、否决 {len(rejected_items)} 条" if rejected_items else "")
          + "），设定集生成完成")
    msg = "stage1 完成"
    if a3_warnings:
        msg += "｜⚠️ " + "；".join(a3_warnings)
    return True, msg


# ---------------------------------------------------------------- engine: self
#: engine: self 下阶段 1 的合格判据（任务书头与 self_done 共用同一句话）
#: 2026-11-11：产物**不再直接写正式路径** —— 先写候选区、作者批准、程序才合成。
SELF_TARGET = "data/setting/setting.json"
SELF_CRITERIA = ("产物写到候选区（路径见上），内容须是有效 JSON 且含四个顶层键"
                 "（characters / world / plot_fragments / timeline），characters 非空；"
                 "作者在界面上批准后，程序才把它合成到 data/setting/setting.json")


def self_done(cfg=None, proj=None, progress=None, **_):
    """engine: self 的完成判定：**作者批准过的**产物才算做完（不调模型）。

    2026-11-11 改：此前只看正式路径上那个文件在不在、是不是有效 JSON ——
    执行方（外部 agent）直接写正式路径就算完成，全流程没有一个人能作主。
    现在过 `utils/product_gate`：候选 → 作者批准 → 合成，程序只承认批准过的那一版。
    锁在这一处，是因为所有调用方（orchestrator / CLI / 将来任何壳）都要经过它。

    兼容说明：正式路径上已有产物、候选区却没有（升级前的老项目）→ 提示把现有
    产物搬进候选区，**不自动批准**。自动批准等于这把锁是假的。
    """
    from utils import product_gate as pg
    rel = SELF_TARGET
    root = Path(".")
    st = pg.status(root, 1, rel)
    if st["state"] == "pending":
        return False, ("设定集候选已就位，**等作者批准**（%s）。批准后程序才会把它"
                       "合成到正式路径。" % st["pending"])
    if st["state"] == "stale":
        return False, st["why"]
    if st["state"] == "approved":
        ok, msg, _info = pg.promote(root, 1, rel)
        if not ok:
            return False, msg
        print("[stage1] %s" % msg)
    elif not Path(rel).exists():
        return False, "设定集还没就绪：" + st["why"]
    else:
        return False, pg.legacy_hint(1, rel)
    ok, errs = validate_setting(rel)
    if ok:
        return True, "设定集校验通过（已按批准版本合成）"
    return False, "设定集还没就绪：" + "；".join(errs)


def settle_self(cfg=None, proj=None, progress=None, **_):
    """产物已到位后要补的**确定性**收尾（零 token）。目前两件：

    1. 碎片多批提炼结果 → 合并成 scraps_merge.json（原本由 run_stage 的
       `run_scraps_merge` 在 Python 侧做，self 模式下没人做）；
    2. 设定库引用索引 materials/vault_links.md（run_stage 里同一步）。

    失败只打印、不抛 —— 收尾是增强，不该把"产物已经齐了"判成失败。
    """
    merged = None
    try:
        batch_files = sorted(Path("data/setting").glob("scraps_merge_b*.json"))
        if batch_files and not Path(SCRAPS_MERGE).exists():
            merged, merged_path = merge_scraps_batches([str(p) for p in batch_files], SCRAPS_MERGE)
            print("[stage1] 碎片多批结果已合并 → %s（%d 个信息点）"
                  % (merged_path, len(merged.get("points") or [])))
    except Exception as e:                                    # noqa: BLE001
        print("[stage1] 碎片批次合并失败（不影响设定集）：%s: %s" % (type(e).__name__, e))
    try:
        if Path("data/setting/setting.json").exists():
            from build_vault_links import build_vault_links
            vault_links = ((proj or {}).get("vault", {}) or {}).get(
                "vault_links", "materials/vault_links.md")
            total, srcs = build_vault_links(Path("data/setting/setting.json"), vault_links)
            print("[stage1] 设定库引用索引：%d 条目 / %s 素材 → %s" % (total, srcs, vault_links))
    except Exception as e:                                    # noqa: BLE001
        print("[stage1] vault_links 生成失败（不影响设定集）：%s: %s" % (type(e).__name__, e))


def emit_tasks(cfg, proj, progress=None, task_dir=None, with_scraps=None, **_):
    """产出阶段 1 要外部执行的任务书（**零 token**）。返回 utils.self_tasks 的形状。

    这里做的**只有确定性准备**：扫素材 / 去重 / 写 manifest / 碎片聚类索引 ——
    与 run_stage 开头逐字相同的几步 —— 然后调用既有的 `build_*_task` 出任务书。
    绝不调模型、绝不写设定集产物（产物是执行方的事）。

    ⚠️ 顺带说明一个刻意的不对称：`run_stage` 在"素材无变化"时直接复用设定集，
    这里也照做（`done=True`），但判据必须同时满足"设定集存在且有效" ——
    只看指纹会把"刚出过任务书、产物还没写"误判成"无需执行"。
    """
    from utils import self_tasks as st

    mats_cfg = proj.get("materials", {}) or {}
    materials_dir = mats_cfg.get("dir", "materials/raw")
    scraps_dir = mats_cfg.get("scraps_dir", SCRAPS_DIR_DEFAULT)
    if with_scraps is None:
        with_scraps = bool(mats_cfg.get("use_scraps", True))
    manifest_path = Path("data/setting/materials_manifest.json")
    normalized_dir = "data/setting/normalized"
    setting_path = Path("data/setting/setting.json")

    # ---- ① 原始碎片（确定性聚类）：缺哪批提哪批 ----------------------------
    tasks = []
    scraps_index, scraps_batches = None, []
    if with_scraps:
        scraps_index, scraps_batches, warnings = prepare_scraps(scraps_dir, SCRAPS_INDEX)
        for w in warnings:
            print("[stage1] [碎片] %s" % w)
        if scraps_index and scraps_batches:
            multi = len(scraps_batches) > 1
            for i, batch in enumerate(scraps_batches, 1):
                out = ("data/setting/scraps_merge_b%02d.json" % i) if multi else SCRAPS_MERGE
                if Path(out).exists():
                    continue
                name = ("scraps_b%02d.md" % i) if multi else "scraps.md"
                body = build_scraps_task(SCRAPS_INDEX, scraps_dir, out,
                                         batch=batch if multi else None)
                tasks.append(st.write_task(
                    1, name, body, [out],
                    "JSON 含 points 数组（conflicts / open_questions 若出现必须是数组）",
                    note="碎片的其余批次尚未提炼时，先把它们都做完再重跑 —— "
                         "多批结果由程序合并成 %s" % SCRAPS_MERGE,
                    task_dir=task_dir, stage_name="素材归并（原始碎片）"))
            if tasks:
                # 碎片提炼没做完就出归并任务书，模型拿不到碎片结论 —— 先让碎片跑完。
                return st.summarize(1, tasks,
                                    hint="碎片提炼任务书已生成（%d 份）。做完重跑，"
                                         "程序会先把多批结果合并，再出设定集归并任务书。"
                                         % len(tasks))

    # ---- ② 素材清单（扫描 + 去重 + 指纹）-----------------------------------
    manifest = scan_materials(materials_dir, normalized_dir)
    if not manifest and not scraps_index:
        ok, _errs = validate_setting(setting_path)
        if ok:
            return st.summarize(1, [], done=True,
                                hint="materials/raw 没有素材，但有有效的设定集 —— 直接复用")
        return st.summarize(1, [], blocked=(
            "materials/raw 没有素材（%s），也没有既有设定集：请先放素材。" % materials_dir))

    manifest, removed = dedup(manifest)
    active, rejected_items, _ledger = _ledger_split(manifest)
    if not active and rejected_items:
        return st.summarize(1, [], blocked=(
            "materials/raw 的素材全部被作者判否（%d 篇）—— 没有可归并素材。"
            % len(rejected_items)))
    extra_fp = [scraps_index["content_fingerprint"]] if scraps_index else []
    sig = manifest_fingerprint(active, extra_fingerprints=extra_fp)
    prev_sig = _load_prev_fingerprint(manifest_path)
    _write_manifest(active, removed, manifest_path, sig)

    from utils import product_gate as pg
    setting_valid = setting_path.exists() and validate_setting(setting_path)[0]
    # ⚠️ "直接复用"这条捷径必须同时满足"正式路径上那一版是作者批过的"。
    # 只看"文件在 + 指纹没变"的话，绕过候选区直写正式路径也同样被判完成 ——
    # 锁只锁合成，旁边这条捷径就成了后门（2026-11-12 补，见 self_done 的说明）。
    reusable = setting_valid and pg.approved_formal(".", 1, SELF_TARGET)
    if reusable and sig == prev_sig:
        return st.summarize(1, [], done=True,
                            hint="素材没有实质变化（指纹一致），设定集可直接复用")

    extra_inputs = []
    if Path(SCRAPS_MERGE).exists():
        extra_inputs.append(SCRAPS_MERGE)
    body = build_setting_task(proj, manifest_path, normalized_dir,
                              extra_inputs=extra_inputs, manifest=active)
    task = st.write_task(
        1, "setting.md", body, [pg.pending_rel(1, SELF_TARGET)], SELF_CRITERIA,
        note=("素材 %d 条（去重 %d 条%s）；产物写候选区，作者批准后才会被采用"
              % (len(active), len(removed),
                 ("、否决 %d 条" % len(rejected_items)) if rejected_items else "")),
        task_dir=task_dir, stage_name="素材归并（设定集）")
    return st.summarize(1, [task],
                        hint="设定集写完重跑即可（会做有效性校验与状态标注）。")


def main():
    parser = argparse.ArgumentParser(description="NovelForge 阶段1：素材梳理（确定性部分）")
    parser.add_argument("--materials", default="materials/raw")
    parser.add_argument("--normalized", default="data/setting/normalized")
    parser.add_argument("--out", default="data/setting/materials_manifest.json")
    parser.add_argument("--no-dedup", action="store_true", help="跳过相似去重")
    parser.add_argument("--scraps", default=SCRAPS_DIR_DEFAULT,
                        help="原始碎片目录（自由命名、不进 Git）")
    parser.add_argument("--with-scraps", action="store_true",
                        help="本次一并扫描原始碎片并计入素材指纹")
    parser.add_argument("--no-scraps", action="store_true", help="本次完全忽略原始碎片")
    parser.add_argument("--scraps-index", default=SCRAPS_INDEX, help="碎片索引输出路径")
    args = parser.parse_args()

    with_scraps = not args.no_scraps
    scraps_index = None
    if with_scraps:
        scraps_index, _batches, warnings = prepare_scraps(args.scraps, args.scraps_index)
        for w in warnings:
            print("[碎片] %s" % w)
        if scraps_index:
            st = scraps_index["stats"]
            print("原始碎片: %d 个 → %d 簇（%d 合并簇）/ %d 前瞻备忘"
                  % (st["scrap_count"], st["cluster_count"],
                     st["merged_cluster_count"], st["lookahead_count"]))
            print("碎片索引: %s" % args.scraps_index)
        else:
            print("原始碎片: 无（%s）" % args.scraps)

    manifest = scan_materials(args.materials, args.normalized)
    removed = []
    if not args.no_dedup:
        manifest, removed = dedup(manifest)
    active, rejected_items, _ledger = _ledger_split(manifest)
    manifest = active
    extra_fp = [scraps_index["content_fingerprint"]] if scraps_index else []
    _write_manifest(manifest, removed, args.out,
                    manifest_fingerprint(manifest, extra_fingerprints=extra_fp))
    print(f"素材归一化: {len(manifest)} 条保留, {len(removed)} 条去重移除")
    if rejected_items:
        print(f"素材台账: {len(rejected_items)} 条已被作者否决（不进归并）")
    print(f"清单输出: {args.out}")
    return 0 if (manifest or scraps_index) else 1


if __name__ == "__main__":
    raise SystemExit(main())
