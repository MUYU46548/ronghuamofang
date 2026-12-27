# -*- coding: utf-8 -*-
"""素材台账（P0，2026-12-27）—— 确定性、零 token。

## 它解决什么

素材文件是**内容真源**；本模块只记**作者对素材的裁决与证据**，不复制正文：

- 身份 = 内容 sha256。改名/移动不丢判定；改内容 → 新 hash → 旧否决不再生效。
- 状态 = undecided / adopted / uncertain / rejected。默认 undecided 仍可入料，
  只有 `rejected` 才在 stage1 进料时硬排除。
- 历史只追加（`history`）。写入口只给作者（API 层 GUI 双因子）。

`stage1_receipt.json` 是阶段 1 的进料/产出回执：哪些素材进了模型、哪些被
去重/元文件/超限/否决挡掉；哪些素材没有任何可追溯的设定条目。回执只是
**记录**，不阻断 stage1（超限由 stage1 开跑前显式拒绝，不是这里）。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from datetime import datetime
from pathlib import Path

LEDGER_REL = ("data", "setting", "materials_ledger.json")
RECEIPT_REL = ("data", "setting", "stage1_receipt.json")

STATE_UNDECIDED = "undecided"
STATE_ADOPTED = "adopted"
STATE_UNCERTAIN = "uncertain"
STATE_REJECTED = "rejected"

STATE_LABELS = {
    STATE_UNDECIDED: "未判",
    STATE_ADOPTED: "采用",
    STATE_UNCERTAIN: "存疑",
    STATE_REJECTED: "否决",
}

#: 动作 → 台账状态。`clear` 回到未判（历史保留，不删记录）。
ACTIONS = {
    "adopt": STATE_ADOPTED,
    "uncertain": STATE_UNCERTAIN,
    "reject": STATE_REJECTED,
    "clear": STATE_UNDECIDED,
}

_SHA_RE = re.compile(r"^[0-9a-f]{64}$")
_TEXT_EXTS = (".markdown", ".md", ".txt", ".docx", ".doc")
_RECEIPT_SKIP_LIMIT = 500


# ---------------------------------------------------------------- 路径 / 原子写

def _root(root) -> Path:
    return Path(root) if root else Path(".")


def ledger_path(root=".") -> Path:
    return _root(root).joinpath(*LEDGER_REL)


def receipt_path(root=".") -> Path:
    return _root(root).joinpath(*RECEIPT_REL)


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def sha256_file(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


# ---------------------------------------------------------------- 台账读写

def _empty_ledger() -> dict:
    return {"version": 1, "updated_at": "", "entries": {}}


def load(root=".") -> dict:
    """读台账。缺失 = 空表（不是错误）；损坏 = 打 WARN 并按空表，但带上 _corrupt 标记。"""
    p = ledger_path(root)
    data = _empty_ledger()
    if not p.exists():
        return data
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except Exception as e:                                    # noqa: BLE001
        print("[material_ledger] WARN 素材台账损坏，按空表读取：%s" % (str(e)[:140],))
        data["_corrupt"] = str(e)[:140]
        return data
    if not isinstance(raw, dict):
        print("[material_ledger] WARN 素材台账顶层不是对象，按空表读取")
        data["_corrupt"] = "顶层不是对象"
        return data
    entries = raw.get("entries")
    if not isinstance(entries, dict):
        print("[material_ledger] WARN 素材台账缺 entries 对象，按空表读取")
        data["_corrupt"] = "entries 不是对象"
        return data
    data["version"] = raw.get("version") or 1
    data["updated_at"] = raw.get("updated_at") or ""
    data["entries"] = entries
    return data


def _backup_corrupt(root, ledger) -> str:
    p = ledger_path(root)
    if not ledger.get("_corrupt") or not p.exists():
        return ""
    try:
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        dst = p.with_name(p.stem + ".corrupt-" + ts + ".json")
        shutil.copy2(p, dst)
        print("[material_ledger] 台账损坏，已先备份 → %s" % dst.name)
        return dst.name
    except Exception as e:                                    # noqa: BLE001
        print("[material_ledger] WARN 台账损坏备份失败：%s" % (str(e)[:120],))
        return ""


def save(root, data) -> dict:
    """原子写台账。返回写入的对象（不含 _corrupt 等临时键）。"""
    out = dict(data or {})
    out.pop("_corrupt", None)
    out["version"] = out.get("version") or 1
    out["updated_at"] = _now()
    if not isinstance(out.get("entries"), dict):
        out["entries"] = {}
    _atomic_write(ledger_path(root),
                  json.dumps(out, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    return out


def entry_for(ledger, sha):
    sha = str(sha or "").strip().lower()
    e = (ledger or {}).get("entries", {}).get(sha)
    return e if isinstance(e, dict) else None


def stats(ledger, hashes=None) -> dict:
    """状态计数。hashes 给定时只数这些（供界面按当前文件统计）。"""
    counts = {STATE_UNDECIDED: 0, STATE_ADOPTED: 0,
              STATE_UNCERTAIN: 0, STATE_REJECTED: 0}
    entries = (ledger or {}).get("entries") or {}
    wanted = set(hashes) if hashes is not None else None
    for sha, e in entries.items():
        if wanted is not None and sha not in wanted:
            continue
        st = (e or {}).get("state") if isinstance(e, dict) else STATE_UNDECIDED
        counts[st if st in counts else STATE_UNDECIDED] += 1
    return counts


def rejected_hashes(root=".") -> set:
    led = load(root)
    out = set()
    for sha, e in (led.get("entries") or {}).items():
        if isinstance(e, dict) and e.get("state") == STATE_REJECTED:
            out.add(sha)
    return out


def rejected_items(root=".") -> list:
    led = load(root)
    out = []
    for sha, e in (led.get("entries") or {}).items():
        if isinstance(e, dict) and e.get("state") == STATE_REJECTED:
            out.append({"sha256": sha, "name": e.get("name") or "",
                        "reason": e.get("reason") or "",
                        "decided_at": e.get("decided_at") or ""})
    return out


# ---------------------------------------------------------------- 作者裁决

def decide(root, hashes, action, reason="", names=None) -> dict:
    """批量写一条作者裁决。**只写台账，不碰素材正文。**

    - hashes 必须是 64 位 sha256；
    - reject 必填理由（无理由否决留不住）；
    - clear 回到未判，历史保留；
    - 同一状态 + 同一理由重复提交 = skipped（幂等）。
    """
    if not isinstance(hashes, (list, tuple)) or not hashes:
        return {"ok": False, "error": "hashes 必填（素材 sha256 数组）"}
    action = str(action or "").strip().lower()
    if action not in ACTIONS:
        return {"ok": False,
                "error": "action 必须是 adopt / uncertain / reject / clear 之一"}
    clean, invalid = [], []
    for raw in hashes:
        s = str(raw or "").strip().lower()
        if not _SHA_RE.match(s):
            invalid.append(str(raw)[:80])
        elif s not in clean:
            clean.append(s)
    if invalid:
        return {"ok": False, "error": "hashes 含非法 sha256（需 64 位十六进制）",
                "invalid": invalid[:8]}
    reason = str(reason or "").strip()
    if action == "reject" and not reason:
        return {"ok": False,
                "error": "否决必须写理由（说明为什么不用它）—— 无理由的否决留不住"}
    if not isinstance(names, dict):
        names = {}

    led = load(root)
    if led.get("_corrupt"):
        _backup_corrupt(root, led)
    entries = led.get("entries")
    if not isinstance(entries, dict):
        entries = {}
    now = _now()
    changed = 0
    updated = []
    skipped = []
    for sha in clean:
        nm = str(names.get(sha) or names.get(sha.upper()) or "").strip()
        e = entries.get(sha)
        if not isinstance(e, dict):
            if action == "clear":
                skipped.append({"sha256": sha, "reason": "本来就没有判定"})
                continue
            e = {"sha256": sha, "state": STATE_UNDECIDED, "history": []}
            entries[sha] = e
        old_state = str(e.get("state") or STATE_UNDECIDED)
        old_reason = str(e.get("reason") or "")
        new_state = ACTIONS[action]
        if nm:
            e["name"] = nm
        if action == "clear":
            if old_state == STATE_UNDECIDED and not old_reason:
                skipped.append({"sha256": sha, "reason": "本来就是未判"})
                continue
        elif old_state == new_state and old_reason == reason:
            skipped.append({"sha256": sha, "reason": "状态与理由未变"})
            continue
        e["state"] = new_state
        e["reason"] = reason if action != "clear" else ""
        e["decided_at"] = now
        e["decided_by"] = "human"
        hist = list(e.get("history") or [])
        hist.append({"state": new_state, "reason": e["reason"], "at": now,
                     "by": "human", "action": action})
        e["history"] = hist
        changed += 1
        updated.append({"sha256": sha, "state": new_state,
                        "reason": e["reason"], "name": e.get("name") or ""})

    if changed:
        save(root, led)
    return {"ok": True, "changed": changed, "skipped": skipped,
            "updated": updated, "stats": stats(led),
            "ledger_path": str(ledger_path(root))}


# ---------------------------------------------------------------- 回执

def load_receipt(root="."):
    """读上一轮回执；缺失/损坏返回 None（显式 available=false 由调用方给）。"""
    p = receipt_path(root)
    if not p.exists():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception as e:                                    # noqa: BLE001
        print("[material_ledger] WARN 阶段 1 回执解析失败：%s" % (str(e)[:120],))
        return None


def write_receipt(root, receipt) -> dict:
    out = dict(receipt or {})
    out.setdefault("version", 1)
    out.setdefault("generated_at", _now())
    out["updated_at"] = _now()
    _atomic_write(receipt_path(root),
                  json.dumps(out, ensure_ascii=False, indent=2) + "\n")
    return out


def receipt_summary(receipt) -> dict:
    """给界面/HTTP 的精简回执摘要（不含全量 items，但含被跳过清单）。"""
    if not isinstance(receipt, dict) or not receipt:
        return {"available": False}
    out = receipt.get("output") if isinstance(receipt.get("output"), dict) else {}
    items = receipt.get("items") if isinstance(receipt.get("items"), list) else []
    skipped = []
    for it in items:
        if not isinstance(it, dict):
            continue
        if str(it.get("status") or "") == "pending":
            continue
        skipped.append({"name": it.get("name") or it.get("source") or "",
                        "status": it.get("status") or "",
                        "reason": it.get("reason") or ""})
    zero = list(out.get("zero_output") or [])
    still = list(out.get("rejected_still_referenced") or [])
    try:
        batches = int(receipt.get("batches") or 0)
    except (TypeError, ValueError):
        batches = 0
    try:
        resumed_batches = int(receipt.get("resumed_batches") or 0)
    except (TypeError, ValueError):
        resumed_batches = 0
    try:
        resumed_items = int(receipt.get("resumed_items") or 0)
    except (TypeError, ValueError):
        resumed_items = 0
    return {
        "available": True,
        "ok": bool(receipt.get("ok")),
        "error": str(receipt.get("error") or ""),
        "reused": bool(receipt.get("reused")),
        "reuse_reason": str(receipt.get("reuse_reason") or ""),
        "mode": str(receipt.get("mode") or ""),
        "incremental": bool(receipt.get("incremental")),
        "batches": batches,
        "cleanup": bool(receipt.get("cleanup")),
        "resumed_batches": resumed_batches,
        "resumed_items": resumed_items,
        "generated_at": receipt.get("generated_at") or "",
        "updated_at": receipt.get("updated_at") or "",
        "run_id": receipt.get("run_id") or "",
        "counts": receipt.get("counts") if isinstance(receipt.get("counts"), dict) else {},
        "output_available": bool(out.get("available")),
        "zero_output": len(zero),
        "rejected_still_referenced": len(still),
        "untraced_entries": out.get("untraced_entries"),
        "skipped": skipped[:_RECEIPT_SKIP_LIMIT],
        "skipped_total": len(skipped),
    }


# ---------------------------------------------------------------- 素材 ↔ 条目覆盖

def _norm_token(s) -> str:
    s = str(s or "").strip()
    s = s.strip("`'\"“”‘’《》<>[]()（） ")
    s = s.replace("\\", "/").replace("\u00a0", " ")
    s = re.sub(r"\s+", "", s)
    s = s.strip("，,。.;；:：")
    low = s.lower()
    for ext in _TEXT_EXTS:
        if low.endswith(ext):
            return s[:-len(ext)].lower()
    return low


def _item_aliases(item) -> set:
    """一份素材能被 `source` 字符串指到的名字。"""
    cands = [item.get("name"), item.get("source"), item.get("normalized"),
             item.get("original_name")]
    out = set()
    for c in cands:
        n = _norm_token(c)
        if not n:
            continue
        out.add(n)
        base = n.rsplit("/", 1)[-1]
        if base:
            out.add(base)
        out.add(n.replace("/", "__"))
    return {a for a in out if a}


def coverage(setting, items):
    """素材 → 设定条目。返回 `(covered, untraced_entries, total_entries)`。

    `covered`: {sha256: {"count": N, "samples": ["characters: 名字", ...]}}
    `untraced_entries`: source 为空或匹配不上任何素材的条目数（不是"没问题"）。

    匹配先走精确（去掉引号/扩展名/目录后的名字），再做长度 ≥4 的包含兜底——
    `source` 是模型写的，格式不会稳定；兜底让"角色卡_某甲（主要角色）"也能落回
    "角色卡_某甲"。**这不是语义判断**，只是字面可追溯。
    """
    from build_vault_links import collect_entries

    entries = collect_entries(setting if isinstance(setting, dict) else {})
    index = {}
    covered = {}
    for it in items or []:
        if not isinstance(it, dict):
            continue
        sha = str(it.get("sha256") or "").strip().lower()
        if not sha:
            continue
        # 元文件 / 不支持 / 归一化失败没有进入归并，不参与"产出"口径。
        if str(it.get("status") or "") in ("meta", "unsupported", "failed"):
            continue
        if not it.get("normalized") and not it.get("name"):
            continue
        covered.setdefault(sha, {"count": 0, "samples": []})
        for a in _item_aliases(it):
            index.setdefault(a, set()).add(sha)

    untraced = 0
    for src, cat, name in entries:
        n = _norm_token(src)
        base = n.rsplit("/", 1)[-1] if n else ""
        cands = set()
        for token in (n, base):
            if token and token in index:
                cands |= index[token]
        if not cands and n:
            for alias, shas in index.items():
                if len(alias) >= 4 and alias in n:
                    cands |= shas
        if not cands:
            untraced += 1
            continue
        label = f"{cat}: {name}"
        for sha in cands:
            rec = covered.setdefault(sha, {"count": 0, "samples": []})
            rec["count"] += 1
            if len(rec["samples"]) < 5:
                rec["samples"].append(label)
    return covered, untraced, len(entries)


# ---------------------------------------------------------------- 冲突计数（只读）

def conflict_counts(root=".") -> dict:
    """review 级待裁决分歧 → 文件计数。只用于素材页筛选，不改任何东西。"""
    root = _root(root)
    counts = {}

    def _add(key, conflict_id=""):
        key = str(key or "").replace("\\", "/").strip()
        if not key:
            return
        if key.startswith("materials/raw/"):
            key = key[len("materials/raw/"):]
        d = counts.setdefault(key, {})
        d[conflict_id or ""] = True
        # 顶层文件与子目录同名时，调用方优先用完整相对路径查；这里另存
        # basename 只作为手工分歧（往往只记文件名）的兜底。
        base = key.rsplit("/", 1)[-1]
        if base and "/" in key:
            counts.setdefault(base, {})[""] = True

    try:
        from utils import material_state as ms
        cards = ms.collect_cards(root / "materials" / "raw")
        for i, c in enumerate(ms.detect_conflicts(cards)):
            if c.get("severity") != "review":
                continue
            seen = set()
            for v in c.get("values") or []:
                f = str((v or {}).get("file") or "")
                if f and f not in seen:
                    seen.add(f)
                    _add(f, "auto:%d" % i)
    except Exception as e:                                    # noqa: BLE001
        print("[material_ledger] WARN 自动冲突计数失败：%s" % (str(e)[:120],))
    try:
        from utils import manual_conflicts as mc
        for i, c in enumerate(mc.as_conflicts(root)):
            if c.get("decided"):
                continue
            seen = set()
            for v in c.get("values") or []:
                f = str((v or {}).get("file") or "")
                if f and f not in seen:
                    seen.add(f)
                    _add(f, "manual:%s" % (c.get("id") or i))
    except Exception as e:                                    # noqa: BLE001
        print("[material_ledger] WARN 人工分歧计数失败：%s" % (str(e)[:120],))
    return {k: len(v) for k, v in counts.items()}


# ---------------------------------------------------------------- 界面行

def annotate_rows(root, rows) -> dict:
    """把素材文件行与台账/回执/冲突计数合并，返回 `{items, ledger, receipt}`。

    GET /materials/list 与单测共用；不写任何文件。
    """
    led = load(root)
    receipt = load_receipt(root)
    receipt_items = {}
    for it in (receipt or {}).get("items") or []:
        if isinstance(it, dict) and it.get("sha256"):
            receipt_items[str(it["sha256"]).lower()] = it
    out = (receipt or {}).get("output") if isinstance((receipt or {}).get("output"), dict) else {}
    cov = out.get("coverage") if isinstance(out.get("coverage"), dict) else {}
    zero = {str(x).lower() for x in (out.get("zero_output") or [])}
    counts = conflict_counts(root)
    counts_by_rel = {
        str(k).replace("\\", "/"): v for k, v in counts.items()
    }
    states = {STATE_UNDECIDED: 0, STATE_ADOPTED: 0,
              STATE_UNCERTAIN: 0, STATE_REJECTED: 0}
    items = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        item = dict(row)
        sha = str(item.get("sha256") or "").strip().lower()
        e = entry_for(led, sha) if sha else None
        state = str((e or {}).get("state") or STATE_UNDECIDED)
        if state not in states:
            state = STATE_UNDECIDED
        states[state] += 1
        item["state"] = state
        item["state_label"] = STATE_LABELS.get(state, state)
        item["state_reason"] = str((e or {}).get("reason") or "")
        item["state_at"] = str((e or {}).get("decided_at") or "")
        item["state_history"] = len((e or {}).get("history") or [])
        name = str(item.get("name") or "").replace("\\", "/")
        base = name.rsplit("/", 1)[-1]
        item["conflict_count"] = int(counts_by_rel.get(name)
                                      or counts_by_rel.get(base) or 0)
        r = receipt_items.get(sha) if sha else None
        if isinstance(r, dict):
            c = cov.get(sha) if isinstance(cov, dict) else None
            c = c if isinstance(c, dict) else {}
            item["receipt"] = {
                "status": r.get("status") or "",
                "reason": r.get("reason") or "",
                "in_model": bool(r.get("in_model")),
                "reused": bool((receipt or {}).get("reused")),
                "entries": c.get("count", 0) if out.get("available") else None,
                "samples": list(c.get("samples") or []) if out.get("available") else [],
                "zero_output": (sha in zero) if out.get("available") else None,
            }
        else:
            item["receipt"] = None
        items.append(item)
    return {
        "items": items,
        "ledger": {"states": states, "updated_at": led.get("updated_at") or ""},
        "receipt": receipt_summary(receipt),
    }
