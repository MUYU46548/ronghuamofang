# -*- coding: utf-8 -*-
"""外部 Word 稿导入器（活二 · 自由模式 + Word 导入，2026-10-13 规格 v1.1）。

## 干什么

把**已经在墨坊之外写好**的 .docx 稿件导进项目，当成"已写好的章节"，
之后用自由模式（`orchestrator --stages`）挑着跑后面的工序。
解决的实际场景：稿子在外面生成好了，只想拿墨坊的提示词润色 / 校对 / 出 Word。

流程五段：**读取 → 切分 → 预检确认 → 落位 → 对账**。

    python scripts/import_docx.py 稿件.docx                    # 预检清单，确认后落盘
    python scripts/import_docx.py 稿件.docx --preview          # 只看不写
    python scripts/import_docx.py 稿件.docx --yes               # 跳过交互确认
    python scripts/import_docx.py 稿件.docx --as checked        # 落到“校对过”层
    python scripts/import_docx.py 稿件.docx --single            # 兜底1：整本当一章
    python scripts/import_docx.py 稿件.docx --split-by "^第.{1,6}幕"  # 兜底2：自定义分隔
    python scripts/import_docx.py 稿件.docx --json              # 机器可读输出（给接口用）

## 四条红线（问题卡“不可越”）

1. **输入 docx 一个字节都不动**：只读；落盘后复核 sha256，不一致直接判失败。
2. **预检未过不落盘**：没确认（`--yes` / 交互回答 y）之前，一个文件都不写。
3. **切分复用现成件**：走 `book_split.split_chapters`（中文回目 / Chapter /
   编号行 / Markdown 标题四种模式取命中最多），不另起炉灶；docx 的标题样式
   在读取阶段预处理成 `#` 标题，让现成的 Markdown 模式直接认。
4. **落位前打 before-import 快照**（丙3 契约）：`utils.import_guard.preimport`，
   快照失败即中止导入。

## 落位三档 = 起点三档

`data/chapters/{raw,checked,refined}/`。出稿时 stage7 逐章按 refined > checked >
raw 回退，所以导入到哪一层，就等于从哪一道工序开始用：
raw = 检查/润色/出稿都能跑；checked = 跳过校对直接润色；refined = 直接出稿。

## 兜底（不许静默当一章）

整篇识别不出任何章节结构 → 报“未识别出章节结构”+ 两条出路（`--single` /
`--split-by`），**不落任何文件**。

## Agent 模式守卫（P2，2026-10-16）

`gates.agent_mode=true` 时，非 `--preview` 的落盘导入**拒绝执行**（判据单源
utils/agent_guard，与 HTTP 侧 /import/docx 同族）；--preview 零写入不受限。
"""
import argparse
import difflib
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import book_split  # noqa: E402  （scripts/ 顶层模块，自举已在上一行）
from utils.file_io import write_text  # noqa: E402
from utils.project_config import load_project_yaml  # noqa: E402

TIERS = ("raw", "checked", "refined")
TIER_CN = {"raw": "毛坯（raw，从检查起可用）",
           "checked": "校对过（checked，从润色起可用）",
           "refined": "润过（refined，直接出稿）"}
# doctor 里与“导入”直接相关的检查项；其余（全局大纲等）是整书体检，
# 导入时上游工序本来就没跑，**不算导入失败**（否则新书首次导入必报红）。
CHAPTER_CHECKS = ("raw 章节文件", "checked 章节文件", "refined 章节文件")
MAX_INPUT_CHARS = 8_000_000

_HEADING_STYLE = re.compile(r"^(?:Heading|标题)\s*(\d)", re.IGNORECASE)
_HEADING_BARE = re.compile(r"^(?:Heading|标题)\b", re.IGNORECASE)


# ---------------------------------------------------------------- 1. 读取
def _heading_level(paragraph):
    """段落标题级别；非标题返回 0。只认 Heading N / 标题 N 样式。"""
    try:
        name = (paragraph.style.name or "").strip()
    except Exception:                                       # noqa: BLE001
        return 0
    m = _HEADING_STYLE.match(name)
    if m:
        return max(1, min(3, int(m.group(1))))              # book_split 只认 #{1,3}
    if _HEADING_BARE.match(name):
        return 1
    return 0


def extract_text(path):
    """docx → 纯文本（Markdown 形态）：只取文字与标题级别，**不搬格式**。

    标题段转成 `# …` 行，让 `book_split` 现成的“Markdown 标题”模式直接认；
    普通段落各成一段（空行分隔），下游 stage7 合并时才不会把整篇挤成一坨。

    **输入文件只读**（红线1）。
    """
    from docx import Document                                # 延迟 import，缺依赖给可行动报错
    doc = Document(str(path))
    blocks = []
    total = 0
    for p in doc.paragraphs:
        text = (p.text or "").strip()
        if not text:
            continue
        total += len(text)
        if total > MAX_INPUT_CHARS:
            raise ValueError(f"文档超过单次导入上限 {MAX_INPUT_CHARS} 字符，请先分卷")
        lvl = _heading_level(p)
        blocks.append(("#" * lvl + " " + text) if lvl else text)
    return "\n\n".join(blocks)


def _sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _busy_reasons(src):
    """外部 Word 修改导入前的占用检测：Word 锁文件 + 独占打开尝试。

    只读不写输入文件；返回原因列表（空 = 可用）。
    """
    p = Path(src)
    reasons = []
    names = {"~$" + p.name}
    if len(p.name) > 2:
        names.add("~$" + p.name[2:])
    for nm in sorted(names):
        q = p.parent / nm
        if q.exists():
            reasons.append("发现 Word 占用文件 %s" % q.name)
    try:
        if os.access(str(p), os.W_OK):
            fd = os.open(str(p), os.O_RDWR)
            os.close(fd)
    except OSError as e:
        reasons.append("文件不可读写（可能正被 Word 打开）：%s" % e)
    return reasons


def _current_chapter(root, n):
    """当前最接近成品的正文（refined > checked > raw）。返回 `(text, layer)`。"""
    for layer in ("refined", "checked", "raw"):
        p = Path(root) / "data" / "chapters" / layer / ("%02d.md" % int(n))
        if p.is_file():
            return p.read_text(encoding="utf-8"), layer
    return "", ""


def _sentence_changes(old_text, new_text):
    """句级变更（diff）：added / removed / changed，前后句都带上。"""
    from utils.provenance import sentence_key, split_sentences
    a = split_sentences(old_text)
    b = split_sentences(new_text)
    sm = difflib.SequenceMatcher(a=[sentence_key(x) for x in a],
                                 b=[sentence_key(x) for x in b], autojunk=False)
    out = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        if tag == "insert":
            for s in b[j1:j2]:
                out.append({"kind": "added", "before": "", "after": s})
        elif tag == "delete":
            for s in a[i1:i2]:
                out.append({"kind": "removed", "before": s, "after": ""})
        else:                                                   # replace
            old_part, new_part = a[i1:i2], b[j1:j2]
            n = max(len(old_part), len(new_part))
            for k in range(n):
                if k < len(old_part) and k < len(new_part):
                    out.append({"kind": "changed", "before": old_part[k],
                                "after": new_part[k]})
                elif k < len(old_part):
                    out.append({"kind": "removed", "before": old_part[k], "after": ""})
                else:
                    out.append({"kind": "added", "before": "", "after": new_part[k]})
    return out


def _chapter_change(chapter, old_text, old_layer, new_text):
    changes = _sentence_changes(old_text, new_text)
    counts = {"added": 0, "removed": 0, "changed": 0}
    for c in changes:
        counts[c["kind"]] = counts.get(c["kind"], 0) + 1
    return {"chapter": int(chapter), "old_layer": old_layer,
            "old_missing": not bool(str(old_text or "").strip()),
            "old_sha": hashlib.sha256(str(old_text).encode("utf-8")).hexdigest(),
            "new_sha": hashlib.sha256(str(new_text).encode("utf-8")).hexdigest(),
            "counts": counts, "changes": changes}


def _write_change_log(root, payload):
    d = Path(root) / "data" / "canon" / "imports"
    d.mkdir(parents=True, exist_ok=True)
    p = d / ("%s.json" % payload["id"])
    write_text(p, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    return p


# ---------------------------------------------------------------- 2. 切分
def split_text(text, single=False, split_by=None):
    """切章。返回 `(mode, chapters)`；`mode is None` = 未识别（调用方给兜底出路）。

    三种来源：`--single` 整本一章 / `--split-by` 自定义分隔行 / 默认复用
    `book_split.split_chapters`（红线3，不另起炉灶）。
    """
    if single:
        return "整本单章（--single）", [
            {"title": "（整本单章）", "body": text, "start": 0}]
    if split_by:
        try:
            rx = re.compile(split_by, re.MULTILINE)
        except re.error as e:
            return f"自定义分隔规则语法错：{e}", None
        ms = list(rx.finditer(text))
        if not ms:
            return f"自定义分隔规则没有匹配到任何行：{split_by}", None
        chapters = []
        head = text[:ms[0].start()].strip()
        if head:
            chapters.append({"title": "（分隔符前的引子）", "body": head, "start": 0})
        for i, m in enumerate(ms):
            end = ms[i + 1].start() if i + 1 < len(ms) else len(text)
            chapters.append({"title": m.group(0).strip()[:60],
                             "body": text[m.start():end], "start": m.start()})
        return f"自定义分隔（{split_by}）", chapters
    name, chapters = book_split.split_chapters(text)
    if name is None:                                         # detect_pattern 全不适用
        return None, None
    return name, chapters


def _chars(body):
    return len(re.sub(r"\s+", "", body or ""))


def preview_lines(chapters):
    """预检清单：序号 / 标题 / 字数（规格第 3 条：确认才落盘）。"""
    return ["%02d  %-46s %s 字" % (i, (c.get("title") or "").strip()[:46],
                                   _chars(c.get("body")))
            for i, c in enumerate(chapters, 1)]


# ---------------------------------------------------------------- 4/5. 落位 + 对账
def _doctor(root):
    """跑墨坊自己的数据体检（复用 `nfctl.collect_doctor`），并把**与导入无关**的
    红项单独摘出来 —— 新书首次导入时全局大纲当然还不存在，那不是导入的锅。"""
    try:
        from nfctl import collect_doctor
        doc = collect_doctor(Path(root))
    except Exception as e:                                   # noqa: BLE001
        return {"error": f"{type(e).__name__}: {e}"}
    items = doc.get("items", [])
    chapter_blocking = [it.get("name") for it in items
                        if it.get("name") in CHAPTER_CHECKS and not it.get("ok")]
    other = [b for b in doc.get("blocking", []) if b not in CHAPTER_CHECKS]
    doc["chapter_blocking"] = chapter_blocking
    doc["other_blocking"] = other
    note = "章节相关检查全绿" if not chapter_blocking else \
        "章节相关检查有红项：" + "、".join(chapter_blocking)
    if other:
        note += "；另有与导入无关的红项（上游工序尚未跑，属正常）：" + "、".join(other)
    doc["note"] = note
    return doc


def import_docx(src, tier="raw", root=".", yes=False, single=False,
                split_by=None, preview_only=False, overwrite=False,
                interactive=None):
    """导入主流程。返回 dict（`ok` / `status` / `error` / `warnings` / `doctor`…）。

    `interactive=None` 时按 `sys.stdin.isatty()` 判；测试与 HTTP 调用传 False，
    此时未给 `--yes` 就**只出预检清单、不落盘**（红线2，不卡在 stdin 上）。
    """
    root = Path(root)
    src = Path(src)
    res = {"ok": False, "wrote": 0, "tier": tier, "warnings": [],
           "input_file": str(src)}

    if not src.exists():
        res["error"] = f"找不到输入文件：{src}"
        return res
    if src.suffix.lower() != ".docx":
        res["error"] = (f"只支持 .docx（收到 {src.suffix or '无扩展名'}）。"
                        f"请先用 Word 另存为 .docx 再导入")
        return res
    if tier not in TIERS:
        res["error"] = f"落位档只能是 {'/'.join(TIERS)}（收到 {tier}）"
        return res
    if os.path.getsize(src) == 0:
        res["error"] = "输入文件是 0 字节"
        return res
    busy = _busy_reasons(src)
    if busy:
        res.update(status="file_busy",
                   error="输入 docx 正被占用（请先在 Word 里保存并关闭再导入）："
                         + "；".join(busy))
        return res

    try:
        before = _sha256(src)
    except OSError as e:
        res["error"] = f"读不到输入文件：{e}"
        return res

    # ---- 1. 读取（只读）----
    try:
        text = extract_text(src)
    except Exception as e:                                   # noqa: BLE001
        res["error"] = f"读取 docx 失败：{type(e).__name__}: {e}"
        return res
    if not text.strip():
        res["error"] = "文档里没有可导入的文字（空文档？）"
        return res

    # ---- 2. 切分 ----
    mode, chapters = split_text(text, single=single, split_by=split_by)
    if chapters is None or mode is None:
        why = mode if isinstance(mode, str) else "未识别出章节结构"
        res.update(
            error=why,
            suggestions=[
                "出路一：整本当一章 —— 加 --single（章节序号会只有 01）",
                "出路二：自己给分隔规则 —— 加 --split-by \"<正则>\"，"
                "每个匹配行开一章，例如 --split-by \"^第.{1,6}幕\"",
                "先只看不写确认效果：加 --preview",
            ])
        return res

    res.update(pattern=mode, chapters=chapters,
               preview=preview_lines(chapters),
               chapter_count=len(chapters),
               total_chars=sum(_chars(c.get("body")) for c in chapters))

    # ---- 2b. 外部 Word 修改导入：句级 diff（preview 也给，能看清改了什么） ----
    old_before = {}
    changes_preview = []
    for i, ch in enumerate(chapters, 1):
        old_text, old_layer = _current_chapter(root, i)
        old_before[i] = (old_text, old_layer)
        body = (ch.get("body") or "").strip()
        try:
            from utils.text_norm import normalize_chinese_punctuation
            new_approx = normalize_chinese_punctuation(body) + "\n"
        except Exception:                                      # noqa: BLE001
            new_approx = body + "\n"
        changes_preview.append(_chapter_change(i, old_text, old_layer, new_approx))
    res["changes_preview"] = changes_preview

    # ---- 3. 预检（未确认不落盘，红线2/4）----
    if preview_only:
        res.update(ok=True, status="preview")
        return res

    out_dir = root / "data" / "chapters" / tier
    targets = [out_dir / ("%02d.md" % i) for i in range(1, len(chapters) + 1)]
    existing = [t.name for t in targets if t.exists()]
    if existing and not overwrite:
        res.update(status="conflict",
                   error=(f"目标层 {tier}/ 已有 {len(existing)} 个同名章节文件"
                          f"（{'、'.join(existing[:5])}{'…' if len(existing) > 5 else ''}），"
                          f"不静默覆盖"),
                   suggestion="确认要覆盖请加 --overwrite（落盘前会先打 before-import 快照）")
        return res

    if not yes:
        if interactive is None:
            interactive = bool(getattr(sys.stdin, "isatty", lambda: False)())
        if not interactive:
            res.update(ok=True, status="needs_confirm",
                       note="已生成预检清单但**未落盘**：确认无误后加 --yes 再跑一次")
            return res
        print("预检清单（切分结果，确认才落盘）：")
        for line in res["preview"]:
            print("  " + line)
        ans = input("确认落盘到 data/chapters/%s/ ? [y/N] " % tier).strip().lower()
        if ans not in ("y", "yes"):
            res.update(status="aborted", error="已取消，未落盘")
            return res

    # ---- 4. 落位（丙3：动手前先快照）----
    from utils.import_guard import ImportGuardError, preimport
    try:
        entry = preimport("import_docx", root=root)
    except ImportGuardError as e:
        res["error"] = str(e)
        return res
    res["snapshot_id"] = entry.get("snapshot_id")

    out_dir.mkdir(parents=True, exist_ok=True)
    for i, ch in enumerate(chapters, 1):
        body = (ch.get("body") or "").strip()
        _out = out_dir / ("%02d.md" % i)
        write_text(_out, body + "\n")
        res["wrote"] += 1
        # 标点归一化（2026-11-02）：Word 稿里常有直角引号 / 半角引号，不清掉会一路
        # 带到成品。所有写正文的入口都要过这一道 —— 这里是唯一漏掉的。
        try:
            from utils.text_norm import normalize_chapter_file
            normalize_chapter_file(_out)
        except Exception as e:                            # noqa: BLE001
            res["warnings"].append("第 %d 章标点归一化失败：%s" % (i, e))

    # ---- 4b. 逐句变更记录 + 来源标签（外部修改 = 作者改动；新章 = 作者原稿）----
    import_id = "imp-%s" % hashlib.sha256(
        ("%s|%s" % (res.get("snapshot_id") or "", time.time_ns())).encode()
    ).hexdigest()[:12]
    change_chapters = []
    rewrite_receipts = []
    action_receipts = []
    structure_warnings = []
    for i, ch in enumerate(chapters, 1):
        target = out_dir / ("%02d.md" % i)
        new_text = target.read_text(encoding="utf-8")
        old_text, old_layer = old_before.get(i, ("", ""))
        rec = _chapter_change(i, old_text, old_layer, new_text)
        change_chapters.append(rec)
        try:
            from utils import provenance as _pv
            _pv.record_change(
                root, i, old_text, new_text,
                _pv.SOURCE_AUTHOR_EDIT if str(old_text or "").strip()
                else _pv.SOURCE_AUTHOR_ORIGINAL,
                old_default=_pv.default_for_layer(old_layer) if old_layer else "")
        except Exception as e:                            # noqa: BLE001
            res["warnings"].append("第 %d 章来源标签记入失败：%s: %s"
                                   % (i, type(e).__name__, str(e)[:100]))
        # 改稿回执（P1-3）：外部 Word 修改导入后自动生成句级审计回执。
        try:
            from utils import rewrite_audit as _rw_audit
            _rr = _rw_audit.receipt_from_text(
                root, old_text, new_text,
                source="外部 Word 导入", chapter=i,
                name="第%d章 Word 导入" % i)
            if _rr:
                rewrite_receipts.append({"chapter": i, "path": _rr.get("path")})
        except Exception as e:                            # noqa: BLE001
            res["warnings"].append("第 %d 章改稿回执未生成：%s: %s"
                                   % (i, type(e).__name__, str(e)[:100]))
        try:
            from utils import action_receipt as _ar
            _ar_r = _ar.record_file_change(
                root, action="import_docx",
                target="data/chapters/%s/%02d.md" % (tier, i),
                before_text=old_text, after_text=new_text,
                gate={"ok": True, "errors": [], "warnings": []},
                operator="外部 Word 导入",
                meta={"chapter": i, "tier": tier, "docx": src.name,
                      "snapshot_id": res.get("snapshot_id") or ""})
            action_receipts.append({"chapter": i, "path": _ar_r.get("path")})
        except Exception as e:                            # noqa: BLE001
            res["warnings"].append("第 %d 章动作回执未生成：%s: %s"
                                   % (i, type(e).__name__, str(e)[:100]))
        try:
            from utils import structure_warning as _sw
            _sw_r = _sw.record_round(
                root, i, old_text, new_text, source="外部 Word 导入",
                meta={"tier": tier, "docx": src.name})
            if _sw_r:
                structure_warnings.append({"chapter": i, "id": _sw_r.get("id"),
                                           "patch_quota": _sw_r.get("patch_quota")})
        except Exception as e:                            # noqa: BLE001
            res["warnings"].append("第 %d 章结构预警未生成：%s: %s"
                                   % (i, type(e).__name__, str(e)[:100]))
    log_payload = {
        "id": import_id, "at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "source": "外部 Word 修改导入", "docx_name": src.name,
        "docx_sha256": before, "tier": tier,
        "pattern": mode, "snapshot_id": res.get("snapshot_id") or "",
        "chapters": change_chapters,
        "counts": {k: sum(c["counts"].get(k, 0) for c in change_chapters)
                   for k in ("added", "removed", "changed")},
    }
    log_path = _write_change_log(root, log_payload)
    res["import_id"] = import_id
    res["change_log"] = "data/canon/imports/%s.json" % import_id
    res["changes"] = {"counts": log_payload["counts"],
                      "chapters": [{"chapter": c["chapter"],
                                    "old_layer": c["old_layer"],
                                    "old_missing": c["old_missing"],
                                    "counts": c["counts"]}
                                   for c in change_chapters]}
    res["changes_file"] = log_path.name
    res["rewrite_receipts"] = rewrite_receipts
    res["action_receipts"] = action_receipts
    res["structure_warnings"] = structure_warnings
    try:
        from utils import canonical_doc as _cd
        _cp, _cm = _cd.write_manifest(root)
        res["canonical"] = {"path": str(_cp), "book_sha256": _cm.get("book_sha256")}
    except Exception as e:                                # noqa: BLE001
        res["warnings"].append("canonical 清单未更新：%s: %s"
                               % (type(e).__name__, str(e)[:100]))

    # ---- 5. 对账 ----
    res["doctor"] = _doctor(root)
    chap_block = res["doctor"].get("chapter_blocking") or []
    if chap_block:
        res["ok"] = False
        res["status"] = "doctor_failed"
        res["error"] = "导入后数据体检未过（章节相关红项）：" + "、".join(chap_block)
        return res

    target = 0
    try:
        proj = load_project_yaml(str(root / "config" / "project.yaml")) or {}
        target = int((proj.get("book") or {}).get("chapters") or 0)
    except Exception:                                         # noqa: BLE001
        target = 0
    if target and target != res["wrote"]:
        res["warnings"].append(
            f"章节数 {res['wrote']} 与项目目标 {target} 章不一致（黄提示，不拦截）")

    try:
        after = _sha256(src)
    except OSError as e:
        res["ok"] = False
        res["error"] = f"导入后读不到输入文件了：{e}"
        return res
    if after != before:                                       # 红线1
        res["ok"] = False
        res["status"] = "input_modified"
        res["error"] = "输入文件的 sha256 变了 —— 导入器写了你的 Word 原件（红线违规）"
        return res
    res["input_unchanged"] = True

    res.update(ok=True, status="written")
    return res


# ---------------------------------------------------------------- CLI
def _print_result(res):
    if res.get("preview"):
        print("预检清单（切分结果）：")
        for line in res["preview"]:
            print("  " + line)
        print(f"  共 {res['chapter_count']} 章 / {res['total_chars']} 字"
              f"，切分模式：{res['pattern']}")
    if not res.get("ok"):
        print("导入失败：" + str(res.get("error")))
        for s in res.get("suggestions", []):
            print("  · " + s)
        if res.get("suggestion"):
            print("  · " + res["suggestion"])
        return
    if res.get("status") == "preview":
        ch = res.get("changes_preview") or []
        if ch:
            print("逐句差异预览：")
            for c in ch[:8]:
                if c.get("changes"):
                    print("  第%d章 %s → +%d −%d 改%d" % (
                        c["chapter"], c.get("old_layer") or "无旧稿",
                        c["counts"].get("added", 0), c["counts"].get("removed", 0),
                        c["counts"].get("changed", 0)))
        print("（--preview：只看不写，未落盘）")
        return
    if res.get("status") == "needs_confirm":
        print(res.get("note"))
        return
    print(f"导入成功：{res['wrote']} 章 → data/chapters/{res['tier']}/"
          f"（落位：{TIER_CN[res['tier']]}）")
    if res.get("changes"):
        c = res["changes"].get("counts") or {}
        print("逐句差异：+%d −%d 改%d（记录：%s）" % (
            c.get("added", 0), c.get("removed", 0), c.get("changed", 0),
            res.get("change_log") or ""))
    if res.get("snapshot_id"):
        print(f"回退点：{res['snapshot_id']}（python scripts/snapshot.py "
              f"--restore {res['snapshot_id']} --yes）")
    doc = res.get("doctor") or {}
    if doc.get("note"):
        print("体检：" + doc["note"])
    for w in res.get("warnings", []):
        print("提示：" + w)
    print("下一步（自由模式，只跑你勾的）："
          f"python scripts/orchestrator.py --stages {'5,6,7' if res['tier'] == 'raw' else '6,7'}")


def main():
    parser = argparse.ArgumentParser(
        description="外部 Word 稿导入器（读取→切分→预检→落位→对账）")
    parser.add_argument("docx", help="要导入的 .docx（只读，一个字节都不会动）")
    parser.add_argument("--as", dest="tier", default="raw", choices=TIERS,
                        help="落位档：raw=毛坯（默认）/ checked=校对过 / refined=润过")
    parser.add_argument("--yes", action="store_true", help="跳过交互确认直接落盘")
    parser.add_argument("--preview", action="store_true", help="只出预检清单，不落盘")
    parser.add_argument("--single", action="store_true",
                        help="兜底1：识别不出章节结构时，整本当一章")
    parser.add_argument("--split-by", default=None, metavar="REGEX",
                        help="兜底2：自定义分隔行正则（每个匹配行开一章）")
    parser.add_argument("--overwrite", action="store_true",
                        help="允许覆盖目标层已有的同名章节文件（落盘前先打快照）")
    parser.add_argument("--root", default=".", help="项目根（默认当前目录）")
    parser.add_argument("--json", action="store_true", dest="as_json",
                        help="机器可读输出（给接口/脚本用）")
    args = parser.parse_args()

    # Agent 模式守卫（P2，2026-10-16，与 HTTP 侧同族）：/import/docx 早在
    # FORBIDDEN_IN_AGENT_MODE 里（一次性把整本外部稿写进 data/chapters/*，
    # --overwrite 还能盖掉已有章节），CLI 这条路此前**零守卫**。
    # gates.agent_mode=true 下非预览落盘无条件拒（方案A 口径，判据单源
    # agent_guard.cli_approval_gate），位于任何读取/切分/落盘之前；
    # --preview 零写入（只出预检清单）不受限。判据读 --root 指向项目的配置
    # （写进哪个根、按哪个根判），root="." 时 load_project_config 的 CWD
    # 优先语义已覆盖同一份文件。
    if not args.preview:
        from utils import agent_guard
        cfgs = [agent_guard.load_project_config()]
        if str(args.root or ".") != ".":
            try:
                from utils.config_io import load_config_yaml
                cfgs.append(load_config_yaml(
                    os.path.join(str(args.root), "config", "system.yaml")))
            except Exception:                               # noqa: BLE001
                pass                  # 读不到/读坏按关闭（CWD 侧判据仍在）
        if any(agent_guard.agent_mode_enabled(c) for c in cfgs):
            _allowed, evidence = agent_guard.cli_approval_gate()
            action = "/import/docx"
            print(agent_guard.refusal_message(action, evidence,
                                              entry="import_docx.py CLI"))
            agent_guard.log_audit(action, method="CLI", status=403,
                                  source=agent_guard.normalize_source(
                                      os.environ.get("MOFANG_SOURCE")) or "unknown",
                                  detail="blocked: " + evidence)
            return 1

    res = import_docx(args.docx, tier=args.tier, root=args.root, yes=args.yes,
                      single=args.single, split_by=args.split_by,
                      preview_only=args.preview, overwrite=args.overwrite,
                      interactive=False if (args.yes or args.preview) else None)
    if args.as_json:
        out = {k: v for k, v in res.items() if k != "chapters"}
        print(json.dumps(out, ensure_ascii=False, indent=1))
    else:
        _print_result(res)
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
