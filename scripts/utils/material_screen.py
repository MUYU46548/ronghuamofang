# -*- coding: utf-8 -*-
"""素材 AI 初筛（P1，2026-12-27）：只产冲突/噪音候选，不替作者判。

## 为什么

raw 素材几十到几百篇时，人很难逐篇找“同一件事两种说法”和“明显是噪音”的文件。
阶段 1 归并后虽然会产 `merge_audit.json`，但它是**结构化卡**之间的比对；自由文本
素材里的矛盾、占位稿、随手记，机器确定性规则看不见。这里让模型按批看一遍，
把有原文依据的候选摆出来，再由作者在原有界面里拍板。

## 边界（必须守住）

- **只写候选**：不调用 `material_ledger.decide()`，不写 `manual_conflicts` 的
  `decided`，不删/改素材；噪音候选只提示，判否由作者在素材页动手。
- **每一条候选必须有原文证据**：file 必须在本批素材里，quote 必须逐字出现在
  该文件正文（忽略空白差异）；对不上就丢弃，不把“模型觉得很像”当证据。
- **按批看**：每批最多 `MAX_FILES_PER_BATCH` 篇 / `MAX_BATCH_CHARS` 字，按批调用。
  跨批冲突和“素材 vs 已定稿 canon”的冲突仍由阶段 1 归并审计兜底；本模块
  不声称把整本书所有矛盾找全。
- **不替换既有候选**：只有全部批次都成功才落盘；任一批失败保留上一次的报告，
  并明确报第几批失败。
"""
import hashlib
import json
import re
from datetime import datetime
from pathlib import Path

from utils.file_io import read_text, write_text
from utils.validator import parse_llm_json

SCREEN_REL = ("data", "setting", "material_screen.json")

MAX_BATCH_CHARS = 60000
MAX_FILES_PER_BATCH = 20
MAX_SINGLE_FILE_CHARS = 120000
MAX_CONFLICTS_PER_BATCH = 15
MAX_NOISE_PER_BATCH = 10
MAX_OUTPUT_TOKENS = 8000

_SYSTEM = (
    "你是小说素材初筛助手。只输出一个 JSON 对象，不调用工具，不写文件，不解释。"
    "你不替作者做决定，只把有原文依据的候选摆出来。"
)

_RULES = """## 你要找的东西

1. 冲突候选（conflicts）：同一个对象、同一个时期、同一个字段或事实，在不同文件里
   有不同说法。
   - 只报你有把握的明显冲突；只是详略不同、可以同时成立的描述，不算冲突。
   - 因时期/阶段变化而不同（如早期是 A、后期是 B），不算冲突。
   - 每个说法给一个 value（短标签，尽量不超过 30 字）和 quote（原文逐字摘录；
     不得改写、不得省略、不得把两处句子拼成一句）。
   - file 必须用本批给出的“标签”，不能写作本批之外的文件。
2. 疑似噪音（noise）：明显没有可用设定信息的文件，比如通篇是待办、占位、
   和这本书无关的闲话、重复套话。
   - 只报明显的情况；写得短、写得口语化、像素材草稿，都不算噪音。
   - 每篇给一个 quote（原文逐字摘录）和一句 reason。
3. 拿不准的不要报；不要为了凑数而报。不要替作者选哪一版，suggestion 只是倾向，
   可以不知道就留空。

## 输出格式

只输出一个 JSON 对象，不要代码围栏，不要任何解释：

{
  "conflicts": [
    {
      "name": "示例角色",
      "field": "年龄",
      "question": "示例角色现在到底多大？",
      "values": [
        {"value": "二十岁", "file": "角色/示例角色.md", "quote": "她今年二十岁。"},
        {"value": "三十岁", "file": "旧设定/示例角色.md", "quote": "三十岁的她。"}
      ],
      "suggestion": "偏向二十岁（来源较新）",
      "reason": "同一时期两份文件写的年龄不同"
    }
  ],
  "noise": [
    {"file": "草稿/随手记.md", "reason": "全是待办和占位，没有可用设定",
     "quote": "待补"}
  ]
}

上限：本批最多 __MAXC__ 条冲突、__MAXN__ 条噪音；没有就给空数组。
"""


def screen_path(root=".") -> Path:
    return Path(root).joinpath(*SCREEN_REL)


def load_screen(root="."):
    """读上次初筛报告；不存在或损坏返回 None（不把损坏冒充“没扫过”）。"""
    p = screen_path(root)
    if not p.exists():
        return None
    try:
        data = json.loads(read_text(p))
        return data if isinstance(data, dict) else None
    except Exception as e:                                      # noqa: BLE001
        print("[material_screen] WARN 初筛报告解析失败：" + str(e)[:140])
        return None


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


def _clean_text(s, limit):
    s = str(s or "").strip()
    return s[:limit]


def _norm_label(s) -> str:
    s = str(s or "").strip().strip("`").replace("\\", "/")
    while s.startswith("./"):
        s = s[2:]
    return s.lower()


def _norm_ws(s) -> str:
    """只抹掉空白，标点/字词必须原样；引文核验用。"""
    return re.sub(r"\s+", "", str(s or ""))


def _file_aliases(items):
    """一批文件可被引用的标签 → rel 映射。重复/有歧义的短名直接删掉。"""
    alias = {}

    def add(key, rel):
        k = _norm_label(key)
        if not k:
            return
        if k in alias and alias[k] and alias[k] != rel:
            alias[k] = None
        else:
            alias.setdefault(k, rel)

    for it in items:
        rel = str(it.get("rel") or "").replace("\\", "/")
        if not rel:
            continue
        p = Path(rel)
        norm = str(it.get("normalized") or "")
        np = Path(norm) if norm else None
        orig = str(it.get("original_name") or "").strip()
        add(rel, rel)
        add(rel.rsplit(".", 1)[0] if "." in rel else rel, rel)
        if p.suffix:
            add(p.with_suffix("").as_posix(), rel)
        add(p.name, rel)
        if orig:
            add(orig, rel)
            add(Path(orig).with_suffix("").name, rel)
        if np is not None and np.name:
            add(np.name, rel)
            add(np.stem, rel)
    return alias


def _resolve_file(value, aliases):
    k = _norm_label(value)
    if not k:
        return None
    rel = aliases.get(k)
    return rel if isinstance(rel, str) and rel else None


def _valid_conflict(raw, aliases, text_by_rel, batch_i):
    if not isinstance(raw, dict):
        return None, "不是对象"
    name = _clean_text(raw.get("name"), 80)
    field = _clean_text(raw.get("field"), 60)
    if not name or not field:
        return None, "缺 name/field"
    vals = raw.get("values")
    if not isinstance(vals, list):
        return None, "values 不是数组"
    clean, seen = [], set()
    for v in vals[:8]:
        if not isinstance(v, dict):
            continue
        value = _clean_text(v.get("value"), 200)
        quote = _clean_text(v.get("quote"), 500)
        rel = _resolve_file(v.get("file"), aliases)
        if not value or not quote or not rel:
            continue
        if _norm_ws(quote) not in text_by_rel.get(rel, ""):
            continue
        sig = re.sub(r"\s+", "", value).lower()
        if sig in seen:
            continue
        seen.add(sig)
        clean.append({"value": value, "file": rel, "excerpt": quote[:400]})
    if len(clean) < 2:
        return None, "可核验的说法不足 2 个"
    key = name.casefold() + "|" + field.casefold() + "|" + "|".join(sorted(seen))
    cid = "ai-" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:12]
    question = _clean_text(raw.get("question"), 300) or (
        "《%s》的%s有不同说法：哪一个是现在有效的？" % (name, field))
    suggestion = _clean_text(raw.get("suggestion"), 300)
    reason = _clean_text(raw.get("reason"), 300)
    return {
        "id": cid,
        "name": name,
        "field": field,
        "question": question,
        "values": clean,
        "suggestion": suggestion,
        "reason": reason,
        "batch": batch_i,
    }, ""


def _valid_noise(raw, aliases, text_by_rel, items_by_rel, batch_i):
    if not isinstance(raw, dict):
        return None, "不是对象"
    rel = _resolve_file(raw.get("file"), aliases)
    if not rel:
        return None, "file 不在本批"
    reason = _clean_text(raw.get("reason"), 240)
    quote = _clean_text(raw.get("quote"), 500)
    if not reason or not quote:
        return None, "缺 reason/quote"
    if _norm_ws(quote) not in text_by_rel.get(rel, ""):
        return None, "quote 未命中原文"
    it = items_by_rel.get(rel) or {}
    return {
        "sha256": str(it.get("sha256") or ""),
        "rel": rel,
        "reason": reason,
        "quote": quote[:400],
        "batch": batch_i,
    }, ""


def _parse_batch(data, aliases, text_by_rel, items_by_rel, batch_i,
                 max_conflicts, max_noise):
    if not isinstance(data, dict):
        return None, None, "模型没有返回 JSON 对象"
    if "conflicts" not in data or "noise" not in data:
        return None, None, "缺少 conflicts/noise 字段"
    if not isinstance(data.get("conflicts"), list) or not isinstance(data.get("noise"), list):
        return None, None, "conflicts/noise 不是数组"
    conflicts, noise, dropped = [], [], 0
    over = 0
    for raw in data["conflicts"]:
        c, why = _valid_conflict(raw, aliases, text_by_rel, batch_i)
        if c:
            conflicts.append(c)
        else:
            dropped += 1
    for raw in data["noise"]:
        n, why = _valid_noise(raw, aliases, text_by_rel, items_by_rel, batch_i)
        if n:
            noise.append(n)
        else:
            dropped += 1
    if len(conflicts) > max_conflicts:
        over += len(conflicts) - max_conflicts
        conflicts = conflicts[:max_conflicts]
    if len(noise) > max_noise:
        over += len(noise) - max_noise
        noise = noise[:max_noise]
    return conflicts, noise, {"dropped": dropped, "over_limit": over}


def _make_batches(items, batch_chars, max_files, max_single_file_chars):
    """整文件分批；单篇过大的不劈开、不静默丢，单独列在 skipped。"""
    batches, skipped = [], []
    cur, cur_chars = [], 0
    used_chars = 0
    for it in items:
        rel = str(it.get("rel") or "")
        try:
            text = read_text(it["normalized"])
        except Exception as e:                                  # noqa: BLE001
            skipped.append({"rel": rel, "source": str(it.get("source") or ""),
                            "sha256": str(it.get("sha256") or ""),
                            "reason": "读取归一化文件失败：" + type(e).__name__,
                            "chars": 0})
            continue
        chars = len(text)
        if chars > max_single_file_chars:
            skipped.append({"rel": rel, "source": str(it.get("source") or ""),
                            "sha256": str(it.get("sha256") or ""),
                            "reason": "单篇超过初筛上限（%d 字符）" % max_single_file_chars,
                            "chars": chars})
            continue
        entry = {"rel": rel, "sha256": str(it.get("sha256") or ""),
                 "words": it.get("words") or 0, "chars": chars, "text": text,
                 "source": it.get("source") or "",
                 "normalized": str(it.get("normalized") or ""),
                 "original_name": str(it.get("original_name") or "")}
        if cur and (cur_chars + chars > batch_chars or len(cur) + 1 > max_files):
            batches.append(cur)
            cur, cur_chars = [], 0
        cur.append(entry)
        cur_chars += chars + 300
    if cur:
        batches.append(cur)
    return batches, skipped


def _batch_text(batch):
    blocks = []
    for i, f in enumerate(batch, 1):
        blocks.append("### 文件 %d · 标签：%s（约 %d 字）" % (i, f["rel"], f["chars"]))
        blocks.append("<<<素材开始：%s>>>" % f["rel"])
        blocks.append(f["text"].rstrip())
        blocks.append("<<<素材结束：%s>>>" % f["rel"])
        blocks.append("")
    return "\n".join(blocks)


def _prompt_for(batch, batch_i, batch_count, max_conflicts, max_noise):
    rules = _RULES.replace("__MAXC__", str(max_conflicts)).replace(
        "__MAXN__", str(max_noise))
    return (
        "这是第 %d / %d 批素材。只看下面列出的文件；不要猜测本批之外的内容。\n\n"
        "## 本批素材\n\n%s\n%s" % (
            batch_i, batch_count, _batch_text(batch), rules))


def _promote_conflicts(root, conflicts, generated_at):
    """把有原文依据的冲突候选并入 manual_conflicts 的**待裁**队列。

    复用作者已有的“素材裁决”界面；这里只追加待裁条目，不写任何 decided。
    """
    from utils import manual_conflicts as mc
    p = mc.manual_path(root)
    data = None
    if p.exists():
        try:
            data = json.loads(read_text(p))
        except Exception as e:                                  # noqa: BLE001
            return False, 0, "manual_conflicts.json 解析失败（先备份/修复再初筛）：" + str(e)[:120]
        if not isinstance(data, dict) or not isinstance(data.get("conflicts"), list):
            return False, 0, "manual_conflicts.json 形状不对（conflicts 不是数组）"
    else:
        data = {"version": 1, "conflicts": []}
    data.setdefault("version", 1)

    def sig(c):
        vals = []
        for v in (c.get("values") or []):
            raw = v.get("value") if isinstance(v, dict) else v
            vals.append(re.sub(r"\s+", "", str(raw or "")).lower())
        return (str(c.get("name") or "").casefold(),
                str(c.get("field") or "").casefold(),
                tuple(sorted(vals)))

    existing_ids = {str(c.get("id") or "") for c in data["conflicts"]
                    if isinstance(c, dict)}
    existing_sigs = {sig(c) for c in data["conflicts"] if isinstance(c, dict)}
    added = 0
    for c in conflicts:
        if c["id"] in existing_ids or sig(c) in existing_sigs:
            continue
        data["conflicts"].append({
            "id": c["id"],
            "name": c["name"],
            "field": c["field"],
            "question": c["question"],
            "values": [{"value": v["value"], "file": v["file"],
                        "excerpt": v.get("excerpt") or ""}
                       for v in c["values"]],
            "suggestion": c.get("suggestion") or "",
            "current": "",
            "origin": "ai-screen",
            "origin_at": generated_at,
            "reason": c.get("reason") or "",
        })
        existing_ids.add(c["id"])
        existing_sigs.add(sig(c))
        added += 1
    if added:
        mc.save(root, data)
    return True, added, ""


def _log_cost(db, run_id, model, tin, tout, cost):
    if db is None:
        return
    try:
        db.log_cost(run_id or "adhoc", "material_screen", 0, model, tin, tout, cost)
    except Exception as e:                                      # noqa: BLE001
        print("[material_screen] 记账失败（不影响候选）：%s" % str(e)[:140])


def screen_materials(cfg=None, proj=None, client=None, root=".", db=None, run_id=None,
                     materials_dir=None, normalized_dir=None,
                     batch_chars=MAX_BATCH_CHARS, max_files=MAX_FILES_PER_BATCH,
                     max_single_file_chars=MAX_SINGLE_FILE_CHARS,
                     max_conflicts=MAX_CONFLICTS_PER_BATCH,
                     max_noise=MAX_NOISE_PER_BATCH,
                     max_tokens=MAX_OUTPUT_TOKENS):
    """按批初筛素材，只产候选；返回 `(ok, msg, payload)`。

    成功才写 `data/setting/material_screen.json`，并把冲突候选追加进
    `data/setting/manual_conflicts.json`（待作者裁）。失败不覆盖上次报告。
    """
    from utils import cost_tracker
    from utils import material_ledger as ml
    from stage1_consolidate import scan_materials

    root_path = Path(root).resolve()
    if client is None:
        from utils.llm_client import make_client
        if cfg is None:
            from orchestrator import load_config
            cfg = load_config()
        client = make_client(cfg, "architect")

    mats = Path(materials_dir) if materials_dir else root_path / "materials" / "raw"
    norm = Path(normalized_dir) if normalized_dir else root_path / "data" / "setting" / "normalized"
    mats, norm = mats.resolve(), norm.resolve()

    scan_report = {}
    manifest = scan_materials(str(mats), str(norm), report=scan_report)
    # 不在这里先去重：近似重复的两份稿子可能正是“同一件事两种说法”的来源，
    # 先 dedup 会静默认掉一份。疑似重复交给 AI 列为噪音候选，由作者决定。
    rejected_sha = ml.rejected_hashes(root_path)
    active, rejected = [], []
    for it in manifest:
        sha = str(it.get("sha256") or "").strip().lower()
        (rejected if sha and sha in rejected_sha else active).append(it)
    active.sort(key=lambda x: str(x.get("rel") or ""))

    counts = {
        "materials": len(active),
        "screened": 0,
        "batches": 0,
        "conflicts": 0,
        "noise": 0,
        "queued_conflicts": 0,
        "dropped": 0,
        "over_limit": 0,
        "oversize_skipped": 0,
        "rejected": len(rejected),
        "meta": len(scan_report.get("meta") or []),
        "unsupported": len(scan_report.get("unsupported") or []),
        "failed": len(scan_report.get("failed") or []),
    }
    if not active:
        return False, ("没有可初筛的素材（未判否的可用素材为 0；已判否 %d、元文件 %d、"
                       "类型不支持 %d、归一化失败 %d）。" % (
                           counts["rejected"], counts["meta"], counts["unsupported"],
                           counts["failed"])), None

    batches, skipped = _make_batches(active, int(batch_chars), int(max_files),
                                     int(max_single_file_chars))
    counts["oversize_skipped"] = len(skipped)
    if not batches:
        return False, ("这些素材都没有进入初筛：%d 篇因单篇过大/读取失败被跳过。"
                       "请先拆分大文件。" % len(skipped)), None

    all_conflicts, all_noise = [], []
    seen_conflicts, seen_noise = set(), set()
    dropped = over = 0
    total_in = total_out = 0
    total_cost = 0.0
    model_last = ""
    batch_meta = []
    for bi, batch in enumerate(batches, 1):
        # 在同一批里反复撞见同一文件时，同时支持 rel / 归一化名 / 唯一短名。
        aliases = _file_aliases(batch)
        text_by_rel = {f["rel"]: _norm_ws(f["text"]) for f in batch}
        items_by_rel = {f["rel"]: f for f in batch}
        prompt = _prompt_for(batch, bi, len(batches), int(max_conflicts), int(max_noise))
        try:
            text, usage, model, finish = client._post_chat(
                [{"role": "system", "content": _SYSTEM},
                 {"role": "user", "content": prompt}],
                temperature=0.1, max_tokens=int(max_tokens))
        except Exception as e:                                  # noqa: BLE001
            return False, ("第 %d/%d 批初筛调用失败（未覆盖上次报告）：%s: %s"
                           % (bi, len(batches), type(e).__name__, str(e)[:200])), None
        tin = int((usage or {}).get("prompt_tokens") or 0)
        tout = int((usage or {}).get("completion_tokens") or 0)
        total_in += tin
        total_out += tout
        model_last = model or model_last
        try:
            cost = float(cost_tracker.estimate_cost_yuan(tin, tout, model))
        except Exception:
            cost = 0.0
        total_cost += cost
        _log_cost(db, run_id, model, tin, tout, cost)
        if finish == "length":
            return False, ("第 %d/%d 批输出被截断（finish_reason=length），"
                           "候选不完整已丢弃；上次报告保持不变。" % (bi, len(batches))), None
        if finish == "stopped":
            return False, "第 %d/%d 批被停止；上次报告保持不变。" % (bi, len(batches)), None
        data = parse_llm_json(text)
        batch_conflicts, batch_noise, stats = _parse_batch(
            data, aliases, text_by_rel, items_by_rel, bi,
            int(max_conflicts), int(max_noise))
        if batch_conflicts is None:
            tail = (text or "")[-160:]
            return False, ("第 %d/%d 批没有给出可用的 JSON（%s）；上次报告保持不变。"
                           " 模型原文尾部：%s" % (bi, len(batches), stats, tail)), None
        dropped += stats["dropped"]
        over += stats["over_limit"]
        for c in batch_conflicts:
            if c["id"] not in seen_conflicts:
                seen_conflicts.add(c["id"])
                all_conflicts.append(c)
        for n in batch_noise:
            key = n["sha256"] or n["rel"]
            if key not in seen_noise:
                seen_noise.add(key)
                all_noise.append(n)
        batch_meta.append({
            "index": bi, "files": [f["rel"] for f in batch],
            "chars": sum(f["chars"] for f in batch),
            "conflicts": len(batch_conflicts), "noise": len(batch_noise),
        })

    generated_at = _now()
    ok_p, added, err = _promote_conflicts(root_path, all_conflicts, generated_at)
    if not ok_p:
        return False, "冲突候选写入素材裁决队列失败：" + err, None

    try:
        from utils.engine import resolve_engine
        engine = resolve_engine(cfg or {})
    except Exception:
        engine = ""
    report = {
        "version": 1,
        "generated_at": generated_at,
        "ok": True,
        "engine": engine,
        "model": model_last,
        "counts": dict(counts, screened=sum(len(b["files"]) for b in batch_meta),
                       batches=len(batch_meta), conflicts=len(all_conflicts),
                       noise=len(all_noise), queued_conflicts=added,
                       dropped=dropped, over_limit=over),
        "batches": batch_meta,
        "conflicts": all_conflicts,
        "noise": all_noise,
        "skipped": skipped,
        "scope": {
            "materials": [{"rel": str(it.get("rel") or ""),
                           "sha256": str(it.get("sha256") or ""),
                           "words": it.get("words") or 0}
                          for it in active],
            "rejected": [str(it.get("rel") or "") for it in rejected],
        },
        "tokens": {"input": total_in, "output": total_out},
        "cost_yuan": total_cost,
    }
    try:
        write_text(screen_path(root_path),
                   json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    except Exception as e:                                      # noqa: BLE001
        return False, "初筛报告写盘失败：" + type(e).__name__ + ": " + str(e)[:160], None

    msg = ("AI 初筛完成：扫了 %d 篇 / %d 批，冲突候选 %d 处、疑似噪音 %d 篇"
           % (report["counts"]["screened"], report["counts"]["batches"],
              report["counts"]["conflicts"], report["counts"]["noise"]))
    if counts["oversize_skipped"]:
        msg += "；另有 %d 篇因单篇过大跳过" % counts["oversize_skipped"]
    if added:
        msg += "；%d 处冲突已送入设定页待裁决" % added
    return True, msg, report
