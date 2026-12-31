# -*- coding: utf-8 -*-
"""下一本书的验收参照线（OB35 §5.9 建议初值；问卷 1231 N2=A 已拍板）。

## 口径

十四项指标全部来自 OB35 人工改稿报告 `docs/OB35-人工改稿前后分析-20261229.md`
§5.9（本机文档，不进 Git；问卷 1231 N2 用户选 A“按 §5.9 建议初值全采纳”）。

**只读、零 token、断网可跑**：不改任何产物，不调模型。能测的用现有唯一实现量：
  · 逐字保留 / 新写句 / 编辑量 / 轮次 / 回退 → `rewrite_audit` + `human_edit_rate`；
  · 单章对白占比 / 含对白段 / 单句成段 / 模板词频 → `rewrite_audit.text_metrics`；
  · 单章偏离细纲 → `structure_warning.target_words`（同一份细纲口径）；
  · 时间锚 / 原句被误改 / 回归 → `fact_ledger` + `anchor_guard`；
  · 事实冲突 → `fact_ledger.check`；
  · 导出硬闸 → `data/state/export_receipt.json`（`utils.export_check` 落的那份）。

**缺数据就写未测**（`unmeasured`），不把“没启用/没记录”冒充通过或 0：
  · 写前裁定卡 / 回归锚未启用 -> 对应行 `unmeasured`，明说“未生效（不是通过）”；
  · 没有两版以上历史稿 -> 编辑量 / 回退写 `unmeasured`（只计有记录轮次）；
  · 没有设置角色名 -> 对白标签词频写 `unmeasured`（不编角色名）。

`process_rounds`（过程轮次）是唯一 `manual` 行：自动只测“记录了几轮”，
“设定/时间/称谓类返工 ≤2 轮”需要人/审计归类。

退出码：`ok` = 没有 fail 且没有 unmeasured；`manual` 不算机器失败但会打印出来。
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from utils import anchor_guard as AG
from utils import fact_ledger as FL
from utils import rewrite_audit as RA
from utils import structure_warning as SW
from utils.prose_metrics import strip_body
from utils.word_count import count_cn_words

VERSION = 1

#: 参照线唯一定义（值就是 §5.9 建议初值；改这里 = 改验收线）。
TARGETS = {
    "sentence_retention": {"label": "终稿逐字保留率（初版句）", "target": "≥40%",
                           "op": "min", "limit": 0.40, "unit": "ratio"},
    "new_sentence_ratio": {"label": "新写句占比", "target": "≤40%",
                           "op": "max", "limit": 0.40, "unit": "ratio"},
    "outline_deviation": {"label": "单章字数相对细纲偏差", "target": "≤15%",
                          "op": "max", "limit": 15.0, "unit": "pct"},
    "late_week_big_edit": {"label": "最后一周新增/重写 ≥3000 字的大改", "target": "0 次",
                           "op": "max", "limit": 0, "unit": "count"},
    "time_anchor_coverage": {"label": "章节时间锚覆盖", "target": "100%",
                             "op": "min", "limit": 1.0, "unit": "ratio"},
    "fact_conflicts": {"label": "同一（主体,属性）多值硬冲突", "target": "0",
                       "op": "max", "limit": 0, "unit": "count"},
    "author_quote_misedit": {"label": "作者原句被误改", "target": "0",
                             "op": "max", "limit": 0, "unit": "count"},
    "regression": {"label": "已修项回归", "target": "0",
                   "op": "max", "limit": 0, "unit": "count"},
    "export_gate": {"label": "导出硬闸门", "target": "一次通过（strict exit 0）",
                    "op": "bool_true", "limit": True, "unit": "bool"},
    "auto_rollback": {"label": "被整轮回退的自动改写", "target": "0 轮",
                      "op": "max", "limit": 0, "unit": "count"},
    "edit_volume": {"label": "总字面编辑量 / 终稿正文字符", "target": "≤0.6（只计有记录轮次）",
                    "op": "max", "limit": 0.6, "unit": "ratio"},
    "template_ranhou": {"label": "模板词频 · “然后”（每万字）", "target": "≤5",
                        "op": "max", "limit": 5.0, "unit": "per10k"},
    "template_not_but": {"label": "模板词频 · “不是…而是”（每万字）", "target": "≤1",
                         "op": "max", "limit": 1.0, "unit": "per10k"},
    "template_dialogue_tag": {"label": "对白标签词频 · 角色名+说（每万字）", "target": "≤1",
                              "op": "max", "limit": 1.0, "unit": "per10k"},
    "dialogue_char_share": {"label": "对白字符占比", "target": "15%–20%",
                            "op": "range", "limit": [0.15, 0.20], "unit": "ratio"},
    "dialogue_para_share": {"label": "含对白段占比", "target": "≥40%",
                            "op": "min", "limit": 0.40, "unit": "ratio"},
    "single_sentence_para": {"label": "单句成段比例", "target": "≤20%",
                             "op": "max", "limit": 0.20, "unit": "ratio"},
    "process_rounds": {"label": "被记录的过程轮次", "target": "先测量；设定/时间/称谓类返工 ≤2 轮",
                       "op": None, "limit": None, "unit": "count"},
}

_HIST_RE = re.compile(r"^ch(\d+)_v(\d+)\.md$")
_NOT_BUT_RE = re.compile(r"不是[^。！？\n]{0,30}而是")


def _read(p):
    try:
        return Path(p).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _chapters(root):
    nums = set()
    for layer in ("raw", "checked", "refined"):
        d = Path(root) / "data" / "chapters" / layer
        if d.is_dir():
            for p in d.glob("*.md"):
                if p.stem.isdigit():
                    nums.add(int(p.stem))
    d = Path(root) / "data" / "canon" / "cards"
    if d.is_dir():
        for p in d.glob("*.json"):
            if p.stem.isdigit():
                nums.add(int(p.stem))
    return sorted(nums)


def _final_texts(root, chapters):
    out = {}
    for n in chapters:
        try:
            text, layer = AG.chapter_text(root, n)
        except Exception:                                       # noqa: BLE001
            text, layer = "", ""
        if str(text or "").strip():
            out[n] = (text, layer)
    return out


def _history(root):
    """按章聚合 `data/chapters/history/chNN_vM.md`：{章: [{v, path, text, mtime}]}。"""
    hist = Path(root) / "data" / "chapters" / "history"
    per = {}
    if not hist.is_dir():
        return per
    for p in hist.iterdir():
        m = _HIST_RE.match(p.name)
        if not m or not p.is_file():
            continue
        try:
            mtime = p.stat().st_mtime
        except OSError:
            continue
        per.setdefault(int(m.group(1)), []).append({
            "v": int(m.group(2)), "path": p, "text": _read(p), "mtime": mtime,
        })
    for k in list(per):
        per[k].sort(key=lambda x: x["v"])
    return per


def _initial_text(root, n, hist):
    raw = Path(root) / "data" / "chapters" / "raw" / ("%02d.md" % int(n))
    if raw.is_file():
        return _read(raw), "raw"
    versions = hist.get(int(n)) or []
    if versions:
        return versions[0]["text"], "history v%d" % versions[0]["v"]
    return "", ""


def _row(id_, measured, status, evidence=None, note=""):
    meta = TARGETS[id_]
    unit = meta.get("unit") or ""
    if isinstance(measured, float):
        if unit == "ratio":
            display = "%.1f%%" % (measured * 100)
        elif unit == "pct":
            display = "%+.1f%%" % measured
        elif unit == "per10k":
            display = "%.1f / 万字" % measured
        else:
            display = "%.2f" % measured
    elif measured is None:
        display = "未测"
    elif unit == "bool":
        display = "通过" if measured else "未通过"
    else:
        display = str(measured)
    return {
        "id": id_, "label": meta["label"], "target": meta["target"],
        "measured": measured, "display": display, "status": status,
        "detail": note, "evidence": list(evidence or []),
    }


def _status(value, target_id):
    meta = TARGETS[target_id]
    op = meta.get("op")
    limit = meta.get("limit")
    if value is None:
        return "unmeasured"
    if op == "min":
        return "pass" if value >= limit else "fail"
    if op == "max":
        return "pass" if value <= limit else "fail"
    if op == "range":
        lo, hi = limit
        return "pass" if lo <= value <= hi else "fail"
    if op == "bool_true":
        return "pass" if value is True else "fail"
    return "manual"


def _character_names(root):
    p = Path(root) / "data" / "setting" / "setting.json"
    if not p.is_file():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception:                                           # noqa: BLE001
        return None
    chars = data.get("characters") if isinstance(data, dict) else None
    if not isinstance(chars, list):
        return None
    names = []
    for c in chars:
        if isinstance(c, dict):
            name = str(c.get("name") or "").strip()
            if name:
                names.append(name)
    return names or None


def _export_receipt(root):
    root = Path(root)
    candidates = []
    state_p = root / "data" / "state" / "export_receipt.json"
    if state_p.is_file():
        candidates.append(state_p)
    out = root / "output"
    if out.is_dir():
        candidates.extend(sorted(out.glob("*_导出回执.json"),
                                 key=lambda p: p.stat().st_mtime, reverse=True))
    for p in candidates:
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except Exception:                                       # noqa: BLE001
            continue
        if isinstance(data, dict) and isinstance(data.get("gate"), dict):
            return p, data
    return None, None


def collect(root, *, now=None):
    """汇总 §5.9 验收参照线。返回机器可读的结构；不写任何文件。"""
    root = Path(root)
    chapters = _chapters(root)
    final_map = _final_texts(root, chapters)
    final_nums = sorted(final_map)
    final_text = "\n\n".join(final_map[n][0] for n in final_nums)
    hist = _history(root)
    rows = []

    # ---- 初稿→终稿：逐字保留 / 新写句 -------------------------------------------------
    kept_sents, base_sents, new_sents, after_sents = 0, 0, 0, 0
    paired, pair_evidence = [], []
    for n in final_nums:
        init, init_src = _initial_text(root, n, hist)
        if not str(init or "").strip():
            continue
        fin = final_map[n][0]
        try:
            sres = (RA.audit(init, fin, name="ch%d" % n).get("sentence_audit") or {})
        except Exception as e:                                  # noqa: BLE001
            pair_evidence.append("第 %d 章句级对齐失败：%s" % (n, str(e)[:80]))
            continue
        kept_sents += int(sres.get("exact_before") or 0)
        base_sents += int(sres.get("before_count") or 0)
        new_sents += int(sres.get("new_after") or 0)
        after_sents += int(sres.get("after_count") or 0)
        paired.append(n)
        pair_evidence.append("第 %d 章：初版 %d 句（%s）→ 终稿 %d 句，逐字保留 %d 句，新句 %d 句"
                             % (n, int(sres.get("before_count") or 0), init_src,
                                int(sres.get("after_count") or 0),
                                int(sres.get("exact_before") or 0),
                                int(sres.get("new_after") or 0)))
    retention = (kept_sents / base_sents) if base_sents else None
    new_ratio = (new_sents / after_sents) if after_sents else None
    rows.append(_row("sentence_retention", retention, _status(retention, "sentence_retention"),
                     pair_evidence,
                     "配对章：%s（初稿=raw 或最早历史版；终稿=最高层）"
                     % ("、".join(str(x) for x in paired) if paired else "无")))
    rows.append(_row("new_sentence_ratio", new_ratio, _status(new_ratio, "new_sentence_ratio"),
                     pair_evidence, "新写句 / 终稿句；同上配对"))

    # ---- 单章偏离细纲 -----------------------------------------------------------------
    devs, dev_evidence, missing_target = [], [], []
    for n in final_nums:
        text = final_map[n][0]
        try:
            target, tsource = SW.target_words(root, n)
        except Exception:                                       # noqa: BLE001
            target, tsource = 0, ""
        if not target:
            missing_target.append(n)
            continue
        hanzi = count_cn_words(strip_body(text))
        dev = round((hanzi - target) / target * 100, 1)
        devs.append((n, dev))
        dev_evidence.append("第 %d 章 %d 汉字 / 目标 %d（%s）= %+.1f%%"
                            % (n, hanzi, target, tsource or "细纲", dev))
    max_dev = max((abs(d) for _, d in devs), default=None)
    rows.append(_row("outline_deviation", max_dev, _status(max_dev, "outline_deviation"),
                     dev_evidence,
                     ("没有细纲目标字数的章：%s" % "、".join(str(x) for x in missing_target))
                     if missing_target else ""))

    # ---- 历史稿：轮次 / 编辑量 / 回退 / 最后一周大改 -----------------------------------
    rounds_total, edit_volume, reverts, big_last_week = 0, 0, [], []
    history_evidence, history_chapters = [], []
    all_mtimes = [v["mtime"] for vs in hist.values() for v in vs]
    latest_mtime = max(all_mtimes) if all_mtimes else None
    cutoff = (latest_mtime - 7 * 86400) if latest_mtime else None
    for n in sorted(hist):
        vs = [v for v in hist[n] if str(v["text"] or "") != ""]
        if len(vs) < 2:
            continue
        history_chapters.append(n)
        rounds_total += len(vs) - 1
        texts = [v["text"] for v in vs]
        for k in range(1, len(vs)):
            prev, cur = texts[k - 1], texts[k]
            hit = RA.audit(prev, cur, name="ch%d v%d->v%d" % (n, vs[k - 1]["v"], vs[k]["v"]))
            vol = RA._edit_volume(prev, cur)
            edit_volume += vol
            delta = len(RA._wsnorm(cur)) - len(RA._wsnorm(prev))
            if (cutoff is not None and vs[k]["mtime"] >= cutoff
                    and (delta >= 3000 or vol >= 6000)):
                big_last_week.append({
                    "chapter": n, "from": vs[k - 1]["v"], "to": vs[k]["v"],
                    "delta_chars": delta, "edit_volume": vol,
                })
            if k >= 2:
                sim = RA._char_similarity(texts[k - 2], cur)
                diff_prev = RA._char_similarity(texts[k - 2], prev)
                if sim >= 0.99 and diff_prev < 0.98:
                    reverts.append({
                        "chapter": n, "round": k + 1,
                        "ratio": round(sim, 4),
                        "detail": "第 %d 章 v%d→v%d 改过之后，v%d 几乎整轮回退（相似度 %.4f）"
                                  % (n, vs[k - 2]["v"], vs[k - 1]["v"], vs[k]["v"], sim),
                    })
            history_evidence.append("第 %d 章 v%d→v%d：编辑量 %d（增删合计）"
                                    % (n, vs[k - 1]["v"], vs[k]["v"], vol))
    denom = len(RA._wsnorm(final_text)) if final_text else 0
    edit_ratio = round(edit_volume / denom, 3) if (rounds_total and denom) else None
    rows.append(_row("late_week_big_edit", (len(big_last_week) if rounds_total else None),
                     _status(len(big_last_week), "late_week_big_edit") if rounds_total else "unmeasured",
                     [json.dumps(x, ensure_ascii=False) for x in big_last_week[:5]],
                     "口径：最后一周（以最新历史稿时间为准）单轮净增 ≥3000 字符，或字面编辑量 ≥6000"
                     "（≈重写 3000 字）"))
    rows.append(_row("auto_rollback", (len(reverts) if rounds_total else None),
                     _status(len(reverts), "auto_rollback") if rounds_total else "unmeasured",
                     [x["detail"] for x in reverts[:5]],
                     "只计有记录轮次（data/chapters/history）"))
    rows.append(_row("edit_volume", edit_ratio,
                     _status(edit_ratio, "edit_volume") if rounds_total else "unmeasured",
                     history_evidence[:12],
                     "分子=有记录轮次的字面编辑量合计；分母=终稿非空白字符数 %d；"
                     "历史章：%s" % (denom, "、".join(str(x) for x in history_chapters) or "无")))
    rows.append(_row("process_rounds", rounds_total, "manual", history_evidence[:12],
                     "自动只测记录轮次；“设定/时间/称谓类返工 ≤2 轮”需要人/审计归类，未自动判"))

    # ---- 时间锚 / 事实冲突 / 原句误改 / 回归 -------------------------------------------
    covered, anchor_ev, missing_anchor = 0, [], []
    time_re = getattr(RA, "_TIME_RE", None)
    for n in final_nums:
        text = final_map[n][0]
        card_res = {}
        try:
            card_res = FL.load_card(root, n)
        except Exception:                                       # noqa: BLE001
            card_res = {}
        card = card_res.get("card") if isinstance(card_res, dict) else None
        card_anchor = str((card or {}).get("time_anchor") or "").strip() if isinstance(card, dict) else ""
        text_hit = bool(time_re.search(strip_body(text))) if time_re else False
        if card_anchor or text_hit:
            covered += 1
            anchor_ev.append("第 %d 章：%s%s" % (
                n, ("裁定卡 time_anchor" if card_anchor else ""),
                ("；正文年月锚" if text_hit else "")))
        else:
            missing_anchor.append(n)
            anchor_ev.append("第 %d 章：裁定卡与正文都没有时间锚" % n)
    coverage = (covered / len(final_nums)) if final_nums else None
    rows.append(_row("time_anchor_coverage", coverage, _status(coverage, "time_anchor_coverage"),
                     anchor_ev, ("缺时间锚的章：%s" % "、".join(str(x) for x in missing_anchor))
                     if missing_anchor else "裁定卡 time_anchor 或正文年月锚任一存在即算覆盖"))

    fact_ev, fact_status = [], "unmeasured"
    try:
        fres = FL.check(root)
    except Exception as e:                                      # noqa: BLE001
        fres = {"active": False, "issues": [], "error": str(e)}
    if fres.get("active"):
        issues = fres.get("issues") or []
        conflicts = [i for i in issues if i.get("code") == "fact_conflict"]
        other = [i for i in issues if i.get("code") != "fact_conflict"]
        fact_status = "fail" if conflicts else ("unmeasured" if other else "pass")
        fact_ev = [i.get("detail") or i.get("code") or "" for i in (conflicts + other)[:8]]
        rows.append(_row("fact_conflicts", len(conflicts), fact_status, fact_ev,
                         "事实台账/裁定卡已启用" if not other else "台账有其他问题，冲突未证明为 0"))
    else:
        rows.append(_row("fact_conflicts", None, "unmeasured", [],
                         "写前裁定卡/事实台账未配置 —— 未生效（不是通过）"))

    try:
        ares = AG.check_book(root)
    except Exception as e:                                      # noqa: BLE001
        ares = {"active": False, "issues": [], "error": str(e)}
    if ares.get("active"):
        issues = ares.get("issues") or []
        q_missing = [i for i in issues if i.get("code") == "locked_quote_missing"]
        q_bad = [i for i in issues if i.get("code") == "bad_locked_quotes"]
        a_hits = [i for i in issues if i.get("code") in ("anchor_regressed", "anchor_missing")]
        other = [i for i in issues if i.get("code") not in (
            "locked_quote_missing", "bad_locked_quotes", "anchor_regressed", "anchor_missing")]
        q_status = "fail" if q_missing else ("unmeasured" if (q_bad or other) else "pass")
        a_status = "fail" if a_hits else ("unmeasured" if other else "pass")
        rows.append(_row("author_quote_misedit", len(q_missing), q_status,
                         [(i.get("detail") or "") for i in (q_missing + q_bad + other)[:8]],
                         "原句锁定 = 裁定卡 locked_quotes；git 不在此判"))
        rows.append(_row("regression", len(a_hits), a_status,
                         [(i.get("detail") or "") for i in (a_hits + other)[:8]],
                         "回归锚 = data/canon/anchors.json + 裁定卡 locked_quotes"))
    else:
        rows.append(_row("author_quote_misedit", None, "unmeasured", [],
                         "回归锚/原句锁定未配置 —— 未生效（不是通过）"))
        rows.append(_row("regression", None, "unmeasured", [],
                         "回归锚/原句锁定未配置 —— 未生效（不是通过）"))

    # ---- 导出硬闸门 -------------------------------------------------------------------
    rp, receipt = _export_receipt(root)
    if receipt is None:
        rows.append(_row("export_gate", None, "unmeasured", [],
                         "没有导出回执 data/state/export_receipt.json（跑一次导出才有）"))
    else:
        gate_ok = bool((receipt.get("gate") or {}).get("ok"))
        errs = list((receipt.get("gate") or {}).get("errors") or [])
        rows.append(_row("export_gate", gate_ok, _status(gate_ok, "export_gate"),
                         [str(x) for x in errs[:8]], "回执：%s" % rp))

    # ---- 终稿文本口径：对白占比 / 单句成段 / 模板词频 ---------------------------------
    fm = {}
    if final_text:
        try:
            fm = RA.text_metrics(final_text)
        except Exception:                                       # noqa: BLE001
            fm = {}
    for id_, key in (("dialogue_char_share", "dialogue_char_ratio"),
                     ("dialogue_para_share", "dialogue_para_ratio"),
                     ("single_sentence_para", "single_sentence_para_ratio")):
        v = fm.get(key) if fm else None
        rows.append(_row(id_, v, _status(v, id_), [],
                         "终稿正文口径（rewrite_audit.text_metrics，同一份实现）"
                         if v is not None else "没有终稿正文可量"))

    if final_text:
        body = strip_body(final_text)
        hanzi = count_cn_words(body)
        denom10k = (hanzi / 10000.0) if hanzi else 0.0
        ranhou = final_text.count("然后")
        not_but = len(_NOT_BUT_RE.findall(body))
        names = _character_names(root)
        tag_count = None
        if names is not None:
            tag_count = sum(body.count(name + "说") for name in names)
        t_ev = ["终稿汉字 %d；然后 %d 次；不是…而是 %d 次" % (hanzi, ranhou, not_but)]
        if tag_count is not None:
            t_ev.append("角色名+说：%s" % "、".join("%s×%d" % (nm, body.count(nm + "说"))
                                                   for nm in names if body.count(nm + "说")))
        for id_, count in (("template_ranhou", ranhou), ("template_not_but", not_but),
                           ("template_dialogue_tag", tag_count)):
            if count is None:
                rows.append(_row(id_, None, "unmeasured", t_ev,
                                 "没有角色名（data/setting/setting.json characters 为空）——未测"))
            else:
                per = (count / denom10k) if denom10k else None
                rows.append(_row(id_, round(per, 1) if per is not None else None,
                                 _status(per, id_), t_ev,
                                 "每万字 = 次数 / 终稿汉字数 × 10000"))
    else:
        for id_ in ("template_ranhou", "template_not_but", "template_dialogue_tag"):
            rows.append(_row(id_, None, "unmeasured", [], "没有终稿正文可量"))

    counts = {"pass": 0, "fail": 0, "unmeasured": 0, "manual": 0}
    for r in rows:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    ok = counts["fail"] == 0 and counts["unmeasured"] == 0
    return {
        "ok": ok, "complete": ok and counts["manual"] == 0, "version": VERSION,
        "root": str(root), "chapters": len(final_nums),
        "counts": counts, "rows": rows,
        "note": ("§5.9 建议初值已按问卷 1231 N2=A 全采纳；本报告只读、零 token；"
                 "manual 行要人归类。"),
    }


def render_text(data):
    rows = data.get("rows") or []
    c = data.get("counts") or {}
    lines = [
        "下一本书的验收参照线（OB35 §5.9 建议初值；问卷 1231 N2=A 全采纳）",
        "=" * 62,
        "项目：%s · 终稿章数：%s" % (data.get("root"), data.get("chapters")),
        "结论：%s（通过 %d / 未过 %d / 未测 %d / 待人工 %d）"
        % ("全部已测通过" if data.get("complete") else
           ("未过或未测" if not data.get("ok") else "已测通过，仍有待人工归类"),
           c.get("pass", 0), c.get("fail", 0), c.get("unmeasured", 0), c.get("manual", 0)),
        "-" * 62,
    ]
    mark = {"pass": "✓", "fail": "✗", "unmeasured": "—", "manual": "?"}
    for r in rows:
        lines.append("%s %s ｜实测 %s ｜目标 %s"
                     % (mark.get(r["status"], "?"), r["label"], r["display"], r["target"]))
        if r.get("detail"):
            lines.append("    " + str(r["detail"]))
        for e in (r.get("evidence") or [])[:6]:
            lines.append("    · " + str(e))
    lines += [
        "-" * 62,
        "记号：✓通过 · ✗未过 · —未测（缺数据/未启用，不冒充通过）· ?待人工归类",
        data.get("note") or "",
    ]
    return "\n".join(lines).rstrip()
