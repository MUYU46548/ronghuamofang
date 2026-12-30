# -*- coding: utf-8 -*-
"""章节正文读写域 —— 用户“自带编辑器”的后端（2026-10-26）。

## 为什么新开一个域模块

用户第 1 条：“我之前提的画线批改之类的都没有，而且编辑还要强制用外部编辑器
打开，没有自带编辑器。”
第 2 条：“第二阶段产物依旧令人崩溃，完全不是一个适合审阅、适合精修、适合讨论
的形态。是整个前端的设计有问题。”

`/chapters/*` 此前已有 7 个端点，散在 `misc.py`（quality/verify）与 `refine.py`
（paragraph 四件套）。本次一口气加 3 个（layers / content / save），按 AGENTS
“某类端点超过 3 个就另开一个域模块，不要堆回 elif 链”收拢到这里 —— 后续
“划线批注”“多版本合并”“三栏审阅台”也住这个文件，不再往 3400 行的分发器里塞。

## 分工：别和"花 token 的模型改稿"混了

- `refine_chapter` / `refine_paragraph` = **LLM 改稿**（用户提意见，模型重写，烧 token）
- 本模块 = **用户手改落盘**（零 token、确定性）

两者共用同一个备份格式 `data/chapters/history/chNN_vM.md`，所以"回退"只有一条
通道，不会出现两套历史（两套历史必然漂移，谁先谁后都说不清）。

## 三条纪律

1. **路径一律经 api.ROOT**。`refine_chapter.HISTORY_DIR = Path("data/chapters/history")`
   是相对路径常量；API 进程 CWD 不等于 ROOT 时会静默写进**另一本书** ——
   这是本仓踩过四次的老坑，不在这里重犯。
2. **手改不改阶段状态**。progress 只归 orchestrator；用户改稿不等于重跑阶段，
   改完 stage 6 仍是 done（产物还在），但下游成品需要重跑阶段 7。
3. **落盘前备份旧稿 + 归一化标点**，与流水线同一套 `utils/text_norm`（幂等）。
"""
import json
import queue
import re
import threading
import time

import nf_api as api

# 三层正文（refined 是成品层，checked 是逻辑检查后，raw 是原稿）
LAYERS = ("raw", "checked", "refined")
_LAYER_DIR = {"raw": "raw", "checked": "checked", "refined": "refined"}

#: layer 的内部名 → 界面上的叫法（前端 App.vue 用的就是这套：原稿/检查稿/润色稿）。
#: 2026-12-02 加：此前 404 文案直接把 `refined` 拼进去，界面上显示
#: “第 1 章的 refined 稿不存在” —— 作者看不懂 refined 是什么。
_LAYER_LABEL = {"raw": "原稿", "checked": "检查稿", "refined": "润色稿"}


def _layer_label(layer):
    """layer 内部名 → 人话。认不出来的原样返回（不猜）。"""
    return _LAYER_LABEL.get(str(layer), str(layer))

# 单章正文上限：超过这个量级多半是误粘贴了整本（编辑器层挡一下，别把盘写爆）
MAX_CHARS = 200_000


def _chapter_path(n, layer):
    return api.ROOT / "data" / "chapters" / _LAYER_DIR[layer] / ("%02d.md" % n)


def _history_dir():
    return api.ROOT / "data" / "chapters" / "history"


def _next_version(n):
    d = _history_dir()
    d.mkdir(parents=True, exist_ok=True)
    nums = []
    for p in d.glob("ch%02d_v*.md" % n):
        m = re.search(r"_v(\d+)\.md$", p.name)
        if m:
            nums.append(int(m.group(1)))
    return (max(nums) + 1) if nums else 1


def _backup(n, path):
    """把当前稿存进 history（空稿不备份）。返回备份文件名或 None。

    备份是**写前**动作：先存旧稿再覆盖，这样"保存"本身可回退（与
    `refine_chapter` 的同一约定）。备份失败不阻断保存（丢一个兜底点，
    不该让用户改了一半的内容存不进去），但要如实返回 None 让界面说清。
    """
    if not path.exists():
        return None
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    if not text.strip():
        return None
    try:
        v = _next_version(n)
        dst = _history_dir() / ("ch%02d_v%d.md" % (n, v))
        dst.write_text(text, encoding="utf-8")
        return dst.name
    except OSError:
        return None


def _target_words():
    """当前单章字数区间（给界面提示"比下限少多少"）。读不到就用出厂默认。"""
    try:
        cfg, _ = api.load_all()
        tw = (cfg.get("chapter") or {}).get("target_words") or []
        if isinstance(tw, (list, tuple)) and len(tw) >= 2:
            return [int(tw[0]), int(tw[1])]
    except Exception:                                        # noqa: BLE001
        pass
    return [4000, 7200]


def _count_words(text):
    try:
        from utils.verify_chapter import count_cn_words
        return int(count_cn_words(text))
    except Exception:                                        # noqa: BLE001
        return len(re.findall(r"[\u4e00-\u9fff]", text))


def _byte_len(text):
    """UTF-8 字节数（用户口径的“整章字节数”）。"""
    return len((text or "").encode("utf-8"))


def _parts_stats(n):
    """加强模式的段群统计（2026-10-27）：每群字数/字节 + 合计。

    “群字数”是判断 `chapter.enhanced_group_words`（默认 1500）该不该调的唯一
    依据 —— 用户原话：“run 完一章后，请把群字数和整章字节数发给我”。这些数字
    本来就在盘上（data/chapters/_parts/NN/gK.md），只是从没被读出来给人看。
    """
    d = api.ROOT / "data" / "chapters" / "_parts" / ("%02d" % n)
    out = []
    if d.is_dir():
        for f in sorted(d.glob("g*.md")):
            m = re.search(r"g(\d+)\.md$", f.name)
            if not m:
                continue
            try:
                t = f.read_text(encoding="utf-8")
            except OSError:
                continue
            out.append({"idx": int(m.group(1)), "words": _count_words(t),
                        "bytes": _byte_len(t)})
    return out


def _title_of(text):
    m = re.search(r"^#{1,6}[ \t]*(第[ \t]*\d+[ \t]*章[^\n]*)$", text, re.M)
    return m.group(1).strip() if m else ""


def _parse_n(h):
    """从 query 取章号；非法返回 (None, 错误消息)。"""
    raw = (h._query().get("n") or [""])[0]
    if not str(raw).isdigit() or int(raw) < 1:
        return None, "n 必填且为正整数（章号）"
    return int(raw), ""


def handle_chapters_layers(h):
    """`GET /chapters/layers?n=3` —— 三层正文的现状（编辑器打开时先看这个）。

    返回每层：是否存在、字数、标题、mtime、是否等于当前最高层。
    为什么不让前端自己 readPreview：那条 IPC 只能读、不数中文、也不认识
    “refined 才是当前稿”这条业务规则；这些判据放后端可单测。
    """
    try:
        n, err = _parse_n(h)
        if n is None:
            return 400, {"ok": False, "error": err}
        out = {}
        last_layer = ""          # 最近改动的层（按 mtime）
        last_mtime = -1.0
        for layer in LAYERS:
            p = _chapter_path(n, layer)
            item = {"layer": layer, "path": str(p), "exists": False,
                    "chars": 0, "bytes": 0, "words": 0, "title": "", "mtime": 0,
                    "mtime_text": ""}
            if p.exists():
                try:
                    text = p.read_text(encoding="utf-8")
                    st = p.stat()
                except OSError:
                    text, st = "", None
                item.update({
                    "exists": True,
                    "chars": len(text),
                    "bytes": _byte_len(text),
                    "words": _count_words(text),
                    "title": _title_of(text),
                })
                if st is not None:
                    item["mtime"] = st.st_mtime
                    item["mtime_text"] = time.strftime(
                        "%Y-%m-%d %H:%M", time.localtime(st.st_mtime))
                    if st.st_mtime > last_mtime:
                        last_mtime = st.st_mtime
                        last_layer = layer
            out[layer] = item
        # “当前稿”= **最高存在的层**（refined > checked > raw），不是 mtime 最新那层。
        # 为什么：三层是同一条产物的三个加工阶段，用户要审阅/精修的是成品层。
        # 用 mtime 裁决会在“三份同一秒写盘”时随机落到 raw（实测夹具就是这么写的，
        # 而且真实流水线里三层的 mtime 常常只差毫秒）—— 编辑器于是默认打开原稿，
        # 用户在错的那层改半天。
        current = ""
        for layer in reversed(LAYERS):
            if out[layer]["exists"]:
                current = layer
                break
        return 200, {
            "ok": True,
            "n": n,
            "layers": out,
            "current_layer": current,
            "last_modified_layer": last_layer,
            "target_words": _target_words(),
            "note": "raw=原稿 · checked=逻辑检查后 · refined=润色后（成品层，编辑器默认打开）",
        }
    except Exception as e:                                   # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def _current_layer(n):
    """当前稿所在层：refined > checked > raw；三层都没有返回 None。

    与 `handle_chapters_layers` 的“当前稿”口径一致（同一判据，不写两遍）。
    """
    for lay in ("refined", "checked", "raw"):
        if _chapter_path(n, lay).exists():
            return lay
    return None


def handle_chapters_content(h):
    """`GET /chapters/content?n=3&layer=refined` —— 读一层正文全文。

    与 `/chapters/layers` 分开：列表页只要元数据（一次拉 40 章也不重），
    编辑器只读**一章一层**的全文。混在一个端点里会让列表带上几十万字。

    **不给 layer 时取“最高存在的层”（refined > checked > raw）**，
    2026-10-31 修正：原默认硬编码 refined，于是外接 Agent 调 `nf_get_chapter`
    读一章只跑过 stage4 的稿时直接 404 —— 而真实项目里大部分章都只有 raw。
    （`_current_layer` 早就按这个规则算，正文端点却没跟上，属于同一判据写两遍。）
    """
    try:
        n, err = _parse_n(h)
        if n is None:
            return 400, {"ok": False, "error": err}
        want = (h._query().get("layer") or [""])[0].strip()
        if want:
            if want not in LAYERS:
                return 400, {"ok": False, "error": "layer 须为 raw / checked / refined"}
            layer = want
        else:
            layer = _current_layer(n)
            if layer is None:
                # 三层都没有：说人话（2026-12-02）。原来写的是
                # “第 N 章的 raw / checked / refined 都不存在”—— 三个内部名一起怼给用户。
                return 404, {"ok": False,
                             "error": "第 %d 章还没有正文（原稿、检查稿、润色稿都还没生成）" % n}
        p = _chapter_path(n, layer)
        if not p.exists():
            return 404, {"ok": False, "error": "第 %d 章的%s还没生成" % (n, _layer_label(layer))}
        text = p.read_text(encoding="utf-8")
        st = p.stat()
        return 200, {
            "ok": True, "n": n, "layer": layer, "content": text,
            "chars": len(text), "bytes": _byte_len(text), "words": _count_words(text),
            "title": _title_of(text),
            "mtime": st.st_mtime,
            "mtime_text": time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime)),
            "target_words": _target_words(),
            # 段群明细（仅 raw 层；重写完成后的 toast 用它报“群字数 + 整章字节”）
            "parts": _parts_stats(n) if layer == "raw" else [],
        }
    except Exception as e:                                   # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_chapters_versions(h):
    """`GET /chapters/versions?n=3` —— 该章的历史版本 + 哪一版是"被压缩前"的（F19）。

    此前版本只躺在 `data/chapters/history/chNN_vM.md` 里，想回溯得自己翻目录。
    这里给出：版本号 / 字数 / 时间 / 路径，并**标出与 progress 里 shrink 记录的
    “压缩前字数”相符的那一版** —— 用户点一下就知道该回退到哪一版。

    只读，零 token。
    """
    import nf_api as api
    from utils.file_io import read_text
    from utils.verify_chapter import count_cn_words

    q = h._query()
    try:
        n = int((q.get("n") or ["0"])[0])
    except (TypeError, ValueError):
        return 400, {"ok": False, "error": "n 必须是章号整数"}
    if n < 1:
        return 400, {"ok": False, "error": "n 必须是正整数"}

    hist = api.ROOT / "data" / "chapters" / "history"
    versions = []
    pat = re.compile(r"^ch%02d_v(\d+)\.md$" % n)
    if hist.is_dir():
        for p in sorted(hist.glob("ch%02d_v*.md" % n)):
            m = pat.match(p.name)
            if not m:
                continue
            try:
                words = count_cn_words(read_text(p))
            except Exception:                                # noqa: BLE001
                words = 0
            versions.append({"version": int(m.group(1)), "words": words,
                             "mtime": time.strftime("%Y-%m-%dT%H:%M:%S",
                                                    time.localtime(p.stat().st_mtime)),
                             "path": str(p)})

    # 压缩记录（progress.stages.*.shrink 里按章号存的 {before, after, ratio}）
    shrink = None
    try:
        from utils.progress_manager import ProgressManager
        pm = ProgressManager(api.ROOT / "data" / "state" / "progress.json")
        for _st in (getattr(pm, "data", {}) or {}).get("stages", {}).values():
            if not isinstance(_st, dict):
                continue
            hit = (_st.get("shrink") or {}).get(str(n))
            if isinstance(hit, dict):
                shrink = hit
                break
    except Exception:                                        # noqa: BLE001
        shrink = None

    pre = None
    if shrink and shrink.get("before"):
        want = int(shrink["before"])
        cands = [v for v in versions if v["words"]]
        if cands:
            # 字数最接近“压缩前”的那一版就是它（容差 5%）
            best = min(cands, key=lambda v: abs(v["words"] - want))
            if abs(best["words"] - want) <= max(30, int(want * 0.05)):
                pre = best["version"]
    for v in versions:
        v["pre_shrink"] = (v["version"] == pre)

    return 200, {"ok": True, "n": n, "count": len(versions), "versions": versions,
                 "pre_shrink_version": pre, "shrink": shrink,
                 "hint": (("被压缩前那一版是 v%d（%d 字），要回退就用 POST /chapters/restore"
                           % (pre, next(v["words"] for v in versions if v["version"] == pre)))
                          if pre else
                          ("还没有版本（第一次写之前不会有备份）；要回退先跑一次精修或手改"
                           if not versions else
                           "没找到与“压缩前字数”相符的版本（可能这章没被压缩过，"
                           "或压缩发生在更早的备份之前）"))}


def handle_chapters_save(h, body):
    """`POST /chapters/save {n, layer, content, expected_mtime?}` —— 手改正文落盘。

    这是用户第 1 条的正解：不经过任何模型，把编辑器里的字存回去。

    四个护栏：
    - **只允许可信 GUI 来源（双因子）**：见下方 2026-10-27 说明。
    - `expected_mtime`：编辑器开着时流水线可能正好重跑完这章。带了就比对，
      不一致返回 409（**不覆盖别人刚写的**），前端提示"重新加载"。
    - 缺章标题自动补：用户常常只贴正文，缺 `## 第N章` 会被下游校验判失败。
      补的时候按 `chapter.title_format` 渲染，与流水线同一套口径。
    - 标点归一化：落盘前跑 `utils/text_norm`（幂等），成品不留半角引号。
    - 写前备份旧稿到 `data/chapters/history/chNN_vM.md`。

    ## 为什么手改正文是 GUI-only（2026-10-27）

    重写/跑流水线是“花 token 的生成”，出问题有 stage 记录、有备份、失败还会自动
    恢复旧稿；而这里**零 token 直接覆盖** raw/checked/refined —— 外部 Agent 一条
    POST 就能静默改写用户已审阅的稿子，且不留下任何"模型写的"痕迹。两者不是一回事。
    故与止烧阈值/Agent 模式同档：`_gui_only` 双因子（来源头 + 主进程签发 token），
    与 `gates.agent_mode` 无关也拦；agent_mode 下另有 `FORBIDDEN_IN_AGENT_MODE` 第二道闸。
    """
    from nf_api_domains.project import _gui_only
    guard = _gui_only(h, "手改章节正文")
    if guard:
        return guard
    try:
        body = body or {}
        raw_n = body.get("n")
        try:
            n = int(raw_n)
        except (TypeError, ValueError):
            return 400, {"ok": False, "error": "n 必填且为正整数（章号）"}
        if n < 1:
            return 400, {"ok": False, "error": "n 必填且为正整数（章号）"}
        layer = str(body.get("layer") or "").strip()
        if layer not in LAYERS:
            return 400, {"ok": False, "error": "layer 须为 raw / checked / refined"}
        content = body.get("content")
        if not isinstance(content, str):
            return 400, {"ok": False, "error": "content 必须是字符串"}
        if not content.strip():
            # 空稿会让下游把"没内容"当成"没写过"，断点续跑于是重写整章 ——
            # 要清空请走版本回退，别用保存。
            return 400, {"ok": False, "error": "内容为空。若要清空本章，请用“历史”回退到旧版本"}
        if len(content) > MAX_CHARS:
            return 400, {"ok": False,
                         "error": "内容过长（%d 字符，上限 %d）—— 单章不会这么长，"
                                  "是不是粘贴了整本？" % (len(content), MAX_CHARS)}

        p = _chapter_path(n, layer)
        # 并发保护：只在调用方主动给了 expected_mtime 时校验（向后兼容）
        expected = body.get("expected_mtime")
        if expected is not None and p.exists():
            try:
                cur_mtime = p.stat().st_mtime
                if abs(cur_mtime - float(expected)) > 0.001:
                    return 409, {
                        "ok": False,
                        "error": "这一章刚被其他操作改写过（可能是流水线重跑），"
                                 "为避免覆盖请你重新加载后再保存",
                        "mtime": cur_mtime,
                    }
            except (TypeError, ValueError, OSError):
                pass

        from utils.text_norm import (normalize_chapter_title,
                                     normalize_chinese_punctuation_with_counts)

        title_added = False
        if not re.search(r"^#{1,6}[ \t]*第[ \t]*\d+[ \t]*章", content, re.M):
            fmt = "第{n}章"
            try:
                from utils.text_norm import load_chapter_title_format
                fmt = (load_chapter_title_format() or "第{n}章").replace("{title}", "")
            except Exception:                                # noqa: BLE001
                pass
            head = fmt.replace("{n}", str(n)).strip() or ("第%d章" % n)
            content = "## " + head + "\n\n" + content.lstrip()
            title_added = True

        # 标题格式归一化 + 标点归一化（幂等；与 stage4/7 同一实现）
        content, _title_fixed = normalize_chapter_title(content)
        content, counts = normalize_chinese_punctuation_with_counts(content)

        old_content = p.read_text(encoding="utf-8") if p.is_file() else ""
        backup = _backup(n, p)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
        st = p.stat()

        # 作者亲手改的稿 = 他自己批过的那一版（产物闸，2026-11-12）。
        # 不留这条痕，下一次自任务运行会把正式路径上的稿子判成"没批过"，
        # 逼作者去 import_legacy —— 那等于把他自己的手稿当可疑物。
        try:
            from utils import product_gate as _pg
            _stage = {"raw": 4, "checked": 5, "refined": 6}[layer]
            _pg.record_author_write(api.ROOT, _stage,
                                    "data/chapters/%s/%02d.md" % (layer, n))
        except Exception:                                    # noqa: BLE001
            pass
        # 逐句来源（P0-3 第二刀）：作者手改后，新/改句标“作者改动”；
        # 没动过的旧句保持原标签（旧工作区没有账的按当前层补默认来源）。
        try:
            from utils import provenance as _pv
            _pok, _pinfo = _pv.record_change(
                api.ROOT, n, old_content, content, _pv.SOURCE_AUTHOR_EDIT,
                old_default=_pv.default_for_layer(layer))
            if not _pok:
                print("[provenance] WARN 作者手改来源未记入：%s" % (_pinfo,))
        except Exception as _pe:                             # noqa: BLE001
            print("[provenance] WARN 作者手改来源记录失败：%s: %s"
                  % (type(_pe).__name__, str(_pe)[:160]))
        # 改稿回执（P1-3）：作者手改后自动落“本轮改了什么/返工/下一版规则”。
        # 只写 data/review/，不改正文、不阻断保存。
        rewrite_receipt = None
        try:
            from utils import rewrite_audit as _rw_audit
            _rr = _rw_audit.receipt_from_text(
                api.ROOT, old_content, content,
                source="作者手改正文", chapter=n,
                name="第%d章 %s 手改" % (n, layer))
            if _rr:
                rewrite_receipt = _rr.get("path")
        except Exception as _re:                             # noqa: BLE001
            print("[rewrite-audit] WARN 手改回执未生成（保存已成功）：%s: %s"
                  % (type(_re).__name__, str(_re)[:160]))

        tw = _target_words()
        words = _count_words(content)
        warn = ""
        if words < tw[0]:
            warn = "字数 %d 低于下限 %d 字（%s）—— 下游体检会因此报不合格" % (
                words, tw[0], "按当前篇幅标准")
        elif words > tw[1]:
            warn = "字数 %d 超过上限 %d 字" % (words, tw[1])

        # P2-1：统一动作回执（时间/hash/Δ/闸门/操作者）+ canonical 清单更新
        action_receipt = None
        canonical = None
        try:
            from utils import canonical_doc as _cd
            _cp, _cm = _cd.write_manifest(api.ROOT)
            canonical = {"path": str(_cp), "book_sha256": _cm.get("book_sha256")}
        except Exception as _ce:                             # noqa: BLE001
            print("[canonical] WARN 清单未更新（保存已成功）：%s: %s"
                  % (type(_ce).__name__, str(_ce)[:140]))
        try:
            from utils import action_receipt as _ar
            _arr = _ar.record_file_change(
                api.ROOT, action="chapter_save",
                target="data/chapters/%s/%02d.md" % (layer, n),
                before_text=old_content, after_text=content,
                gate={"ok": True, "errors": [], "warnings": [warn] if warn else []},
                operator="作者", meta={"chapter": n, "layer": layer,
                                      "rewrite_receipt": rewrite_receipt})
            action_receipt = _arr.get("path")
        except Exception as _ae:                             # noqa: BLE001
            print("[action-receipt] WARN 手改动作回执未生成（保存已成功）：%s: %s"
                  % (type(_ae).__name__, str(_ae)[:140]))

        # P2-2：单轮大改/补丁配额结构预警（未确认会挡该章下一次写作）
        structure_warning = None
        try:
            from utils import structure_warning as _sw
            structure_warning = _sw.record_round(
                api.ROOT, n, old_content, content,
                source="作者手改正文", meta={"layer": layer})
        except Exception as _se:                             # noqa: BLE001
            print("[structure-warning] WARN 结构预警未生成（保存已成功）：%s: %s"
                  % (type(_se).__name__, str(_se)[:140]))

        return 200, {
            "ok": True,
            "n": n,
            "layer": layer,
            "chars": len(content),
            "words": words,
            "title_added": title_added,
            "normalized": {k: v for k, v in counts.items() if v},
            "backup": backup,
            "mtime": st.st_mtime,
            "mtime_text": time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime)),
            "target_words": tw,
            "warning": warn,
            "rewrite_receipt": rewrite_receipt,
            "action_receipt": action_receipt,
            "canonical": canonical,
            "structure_warning": structure_warning,
            "message": "已保存第 %d 章 %s 稿（%d 字）%s"
                       % (n, layer, words, ("；" + warn) if warn else ""),
        }
    except Exception as e:                                   # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_chapters_dispatch(h):
    """`GET /chapters/dispatch?n=3` —— 派单候选（2026-11-25，总账 F7）。

    派单是“一次调用改多段”（作者定）。产出不直接覆盖正文，先落成候选：
    每段一条 `before/after`，作者逐条采用才写回。没有候选 → `exists:false`
    （不是错误：这章还没派过单）。
    """
    from utils import dispatch as dsp
    qs = h._query()
    try:
        n = int((qs.get("n") or ["0"])[0])
    except (TypeError, ValueError):
        return 400, {"ok": False, "error": "n 必填且为章节号"}
    if n < 1:
        return 400, {"ok": False, "error": "n 必填且为章节号"}
    data = dsp.load(api.ROOT, n)
    if not data:
        return 200, {"ok": True, "exists": False, "n": n, "items": []}
    out = {"ok": True, "exists": True, "n": n}
    out.update(data)
    return 200, out


def handle_chapters_dispatch_set(h, body):
    """`POST /chapters/dispatch {n, action, ...}` —— 写候选 / 采用 / 驳回。

    action:
      - `save`：{n, layer?, items:[{id?, para, note?, before?, after}]} —— 把一轮派单的
        产出整份写进去（外部跑完模型后调用它，不经过本进程的模型调用）；
      - `run`：{n, indexes:[段号], notes?:{段号:意见}, layer?, dry_run?} —— **本进程
        跑那次模型调用**，一次调用改多段（2026-11-28）。产出同样落成候选，不碰正文；
      - `apply`：{n, id} —— 采用这一段：走 `refine_paragraph.save_paragraph_text`
        （与手改/精修同一条回写路径，同样进历史版本）；
      - `reject`：{n, id} —— 驳回，只标状态，正文不动。
    """
    from utils import dispatch as dsp
    body = body or {}
    try:
        n = int(body.get("n"))
    except (TypeError, ValueError):
        return 400, {"ok": False, "error": "n 必填且为章节号"}
    if n < 1:
        return 400, {"ok": False, "error": "n 必填且为章节号"}
    action = str(body.get("action") or "").strip()

    # 采用会把候选零 token 直接写进正文 —— 与 /chapters/save、/chapters/candidates/apply
    # 同档：谁能决定哪一版写进书里，是作者的事。Agent 可以写候选（save），
    # 不能替作者拍板（apply）。
    if action == "apply":
        from nf_api_domains.project import _gui_only
        guard = _gui_only(h, "采用派单候选")
        if guard:
            return guard

    if action == "save":
        raw = body.get("items") or []
        if not isinstance(raw, list) or not raw:
            return 400, {"ok": False, "error": "items 必填且非空"}
        items = []
        for i, it in enumerate(raw):
            if not isinstance(it, dict):
                return 400, {"ok": False, "error": "items[%d] 形状不对" % i}
            after = str(it.get("after") or "").strip()
            if not after:
                return 400, {"ok": False, "error": "items[%d].after 不能为空" % i}
            try:
                para = int(it.get("para"))
            except (TypeError, ValueError):
                return 400, {"ok": False, "error": "items[%d].para 必须是段号" % i}
            items.append({
                "id": str(it.get("id") or ("d%d_%d" % (i + 1, n))),
                "para": para,
                "note": str(it.get("note") or ""),
                "before": str(it.get("before") or ""),
                "after": after,
                "status": "open",
            })
        layer = str(body.get("layer") or "").strip() or (_current_layer(n) or "refined")
        if layer not in LAYERS:
            return 400, {"ok": False, "error": "layer 须为 raw / checked / refined"}
        data = dsp.save(api.ROOT, n, items, layer=layer,
                        source=str(body.get("source") or "dispatch"))
        return 200, {"ok": True, "message": "已记下 %d 段候选" % len(items),
                     "items": data["items"]}

    if action == "run":
        # 一次调用改多段（2026-11-28）：这条路会花 token，但一次调用覆盖 N 段。
        # 与 save 的区别：save 是**外部**已跑完模型、把产出送进来；run 是**本进程**
        # 自己跑那次调用。作者定过"分次调用会让成本增加三五倍"，所以默认批量。
        raw_idx = body.get("indexes") or body.get("paras") or body.get("paragraph_indexes")
        if not isinstance(raw_idx, list) or not raw_idx:
            return 400, {"ok": False, "error": "indexes 必填且非同空数组（要改哪几段）"}
        try:
            idxs = [int(x) for x in raw_idx]
        except (TypeError, ValueError):
            return 400, {"ok": False, "error": "indexes 里的值必须都是段号（整数）"}
        notes = body.get("notes") or {}
        if notes and not isinstance(notes, dict):
            return 400, {"ok": False, "error": "notes 须为 {段号: 修改意见}"}
        layer = str(body.get("layer") or "").strip() or (_current_layer(n) or "refined")
        if layer not in LAYERS:
            return 400, {"ok": False, "error": "layer 须为 raw / checked / refined"}
        dry = bool(body.get("dry_run"))

        from utils import dispatch_run as dspr
        try:
            cfg, proj = api.load_all()
            client = None if dry else api._client_for_env(cfg, "polisher")
            res = dspr.run_batch(cfg, proj, n, idxs, notes=notes, client=client,
                                 root=api.ROOT, layer=layer, dry_run=dry)
        except Exception as e:                                # noqa: BLE001
            return 500, {"ok": False, "error": "%s: %s" % (type(e).__name__, str(e)[:200])}
        if not res.get("ok"):
            return 400, {"ok": False, "error": res.get("message") or "派单失败",
                         "missing": res.get("missing"), "extra": res.get("extra")}
        return 200, {"ok": True, "message": res.get("message"),
                     "items": res.get("items"), "missing": res.get("missing"),
                     "extra": res.get("extra"),
                     "tokens_out": res.get("tokens_out")}

    if action in ("apply", "reject"):
        aid = str(body.get("id") or "").strip()
        if not aid:
            return 400, {"ok": False, "error": "id 必填"}
        it = dsp.find(api.ROOT, n, aid)
        if not it:
            return 404, {"ok": False, "error": "没有这条候选：%s" % aid}
        if it.get("status") == "adopted":
            return 200, {"ok": True, "message": "这条已经采用过了"}
        if action == "reject":
            dsp.set_status(api.ROOT, n, aid, "rejected")
            return 200, {"ok": True, "message": "已驳回（正文没动）"}
        try:
            import refine_paragraph
            ok, msg = refine_paragraph.save_paragraph_text(
                n, int(it.get("para")), it.get("after"),
                note="派单采用", root=api.ROOT)
        except Exception as e:                                # noqa: BLE001
            return 500, {"ok": False, "error": "写回失败：%s" % e}
        if not ok:
            return 400, {"ok": False, "error": msg}
        dsp.set_status(api.ROOT, n, aid, "adopted")
        return 200, {"ok": True, "message": "已采用第 %d 段的候选" % (int(it.get("para")) + 1)}

    return 400, {"ok": False, "error": "action 须为 save / run / apply / reject"}


def handle_chapters_rewrite(h, body):
    """`POST /chapters/rewrite {n}` —— 重写整章（走阶段 4，会花 token）。

    这才是"整章重写"的正路。此前的通道各有各的问题：
    - `POST /refine/chapter` 是**精修**（在旧稿上改），不是重写，而且不触发加强模式
    - 手动删文件再跑 orchestrator：对用户来说是不可接受的命令行操作

    要点（判据在 `nf_api.act_rewrite_chapter`）：旧稿先移到
    `data/chapters/rewrite_backup/`，再只跑阶段 4 的这一章。走的是正常写作链路，
    所以 `chapter.enhanced_mode` / 字数区间 / 加强模式自动兜底全部生效。
    """
    try:
        body = body or {}
        try:
            n = int(body.get("n"))
        except (TypeError, ValueError):
            return 400, {"ok": False, "error": "n 必填且为正整数（章号）"}
        if n < 1:
            return 400, {"ok": False, "error": "n 必填且为正整数（章号）"}
        cfg, _ = api.load_all()
        if bool(body.get("stream")):
            # 与 /stage/{n}/run 同一条流式协议（STREAMERS + SSE）：
            # 先建 preview 占位 → 起 job → 把 preview 关联到真实 job_id。
            preview = time.strftime("%Y%m%d_%H%M%S_") + "pending"
            stream_q = queue.Queue(maxsize=10000)
            stop_ev = threading.Event()
            with api.STREAMERS_LOCK:
                api.STREAMERS[preview] = {
                    "queue": stream_q,
                    "stop": stop_ev,
                    "text": [],
                }
            jid, err = api.start_job(
                "rewrite_ch%d" % n,
                api.act_rewrite_chapter_streamed(cfg, n, preview,
                                                 stream_q, stop_ev))
            if err:
                with api.STREAMERS_LOCK:
                    api.STREAMERS.pop(preview, None)
                return 409, {"ok": False, "error": err}
            with api.STREAMERS_LOCK:
                if jid not in api.STREAMERS and preview in api.STREAMERS:
                    api.STREAMERS[jid] = api.STREAMERS.pop(preview)
            return 202, {"ok": True, "job_id": jid, "chapter": n, "stream": True,
                         "message": "已开始流式重写第 %d 章（旧稿已备份到 "
                                    "data/chapters/rewrite_backup/；重写失败会自动放回）" % n}
        jid, err = api.start_job("rewrite_ch%d" % n, api.act_rewrite_chapter(cfg, n))
        if err:
            return 409, {"ok": False, "error": err}
        return 202, {"ok": True, "job_id": jid, "chapter": n,
                     "message": "已开始重写第 %d 章（旧稿已备份到 "
                                "data/chapters/rewrite_backup/；重写失败会自动放回）" % n}
    except Exception as e:                                   # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_chapters_rerun_plan(h):
    """`GET /chapters/rerun/plan?n=3&through=6` —— 只读预览：这次会动哪些文件。

    与真正执行走**同一份** `utils.chapter_rerun.inventory`，所以界面上的
    “影响面”不会和实际行为漂移。零 token、不写盘。
    """
    try:
        q = h._query()
        n = int((q.get("n") or [0])[0] or 0)
        through = int((q.get("through") or [6])[0] or 6)
    except (TypeError, ValueError):
        return 400, {"ok": False, "error": "n / through 必须是整数"}
    if n < 1:
        return 400, {"ok": False, "error": "n 必填且为正整数（章号）"}
    if through not in (4, 5, 6):
        return 400, {"ok": False, "error": "through 只能是 4/5/6"}
    from utils import chapter_rerun
    items = chapter_rerun.inventory(api.ROOT, n, through)
    return 200, {"ok": True, "n": n, "through": through, "items": items,
                 "layers": chapter_rerun.stage_layers(through),
                 "note": "raw 会重写；其余层移到 data/chapters/rerun_backup/ 后按范围重算；"
                         "别的章一个字节不动"}


def handle_chapters_rerun(h, body):
    """`POST /chapters/rerun {n, through, refresh_judge}` —— 单章纵向重跑（4→5→6）。

    与 `/chapters/rewrite`（只重写正文）不是一件事：
    本端点会把**这一章的** checked / checked_pending / refined / 逐章评审作废并重算，
    其他章的三层稿与进度一律不动。阶段级“从阶段 N 重跑”仍是 `reject.py` 的整本语义。
    """
    try:
        body = body or {}
        try:
            n = int(body.get("n"))
        except (TypeError, ValueError):
            return 400, {"ok": False, "error": "n 必填且为正整数（章号）"}
        if n < 1:
            return 400, {"ok": False, "error": "n 必填且为正整数（章号）"}
        try:
            through = int(body.get("through") if body.get("through") is not None else 6)
        except (TypeError, ValueError):
            return 400, {"ok": False, "error": "through 必须是 4/5/6"}
        if through not in (4, 5, 6):
            return 400, {"ok": False,
                         "error": "through 只能是 4/5/6（4=只重写正文；5=+检查；6=+润色）"}
        total = 0
        try:
            _, proj = api.load_all()
            total = int((proj.get("book") or {}).get("chapters") or 0)
        except Exception:                                    # noqa: BLE001
            total = 0
        if total and n > total:
            return 400, {"ok": False, "error": "章号 %d 超过本书章数 %d" % (n, total)}
        cfg, _ = api.load_all()
        jid, err = api.start_job(
            "rerun_ch%d" % n,
            api.act_rerun_chapter(cfg, n, through, bool(body.get("refresh_judge"))))
        if err:
            return 409, {"ok": False, "error": err}
        _scope = {4: "正文", 5: "正文+检查", 6: "正文+检查+润色"}[through]
        return 202, {"ok": True, "job_id": jid, "chapter": n, "through": through,
                     "message": "已开始重跑第 %d 章（范围：%s）。旧文件备份到 "
                                "data/chapters/rerun_backup/，其他章不动" % (n, _scope)}
    except Exception as e:                                   # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_chapters_candidates(h):
    """`GET /chapters/candidates?n=3` —— 这一章的 Best-of-N 候选（B2）。

    返回每个候选的分数与**逐条理由**（打分器 `utils/candidate_score`：确定性、零 token），
    外加胜者是哪个、候选正文（界面要并排读）。
    没有候选 → `exists:false`（不是错误：这章没做过择优）。
    """
    try:
        from utils import best_of_n as bon
        qs = h._query()
        try:
            n = int((qs.get("n") or ["0"])[0])
        except (TypeError, ValueError):
            return 400, {"ok": False, "error": "n 必填且为章节号"}
        if n < 1:
            return 400, {"ok": False, "error": "n 必填且为章节号"}
        res = bon.load_result(n)
        if not res:
            return 200, {"ok": True, "exists": False, "n": n, "candidates": [],
                         "note": "这一章还没做过“多写几版再挑”（设置里 gates.best_of_n 打开后，"
                                 "低分章重写时才会生成候选）"}
        # 正文随结果一起给：界面要三栏并排读，不该再按 path 去读盘（浏览器没有那条通道）
        for c in res.get("candidates") or []:
            cid = str(c.get("id") or "")
            p = api.ROOT / "data" / "state" / "candidates" / ("ch%02d" % n) / (cid + ".md")
            try:
                c["text"] = p.read_text(encoding="utf-8") if p.exists() else ""
            except OSError:
                c["text"] = ""
        res["exists"] = True
        return 200, res
    except Exception as e:                                   # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_chapters_candidates_apply(h, body):
    """`POST /chapters/candidates/apply {n, id}` —— 采用某个候选（B2）。

    为什么与 `/chapters/save` 同族（GUI-only 双因子 + FORBIDDEN_IN_AGENT_MODE）：
    它同样是**零 token 直接覆盖正文**，只是内容来自“多写几版”里的另一版。
    谁来定哪一版写进书里，是作者的决定 —— Agent 能生成候选，不能替作者拍板。
    """
    from nf_api_domains.project import _gui_only
    guard = _gui_only(h, "采用候选稿")
    if guard:
        return guard
    try:
        body = body or {}
        try:
            n = int(body.get("n"))
        except (TypeError, ValueError):
            return 400, {"ok": False, "error": "n 必填且为章节号"}
        cid = str(body.get("id") or "").strip()
        if not cid:
            return 400, {"ok": False, "error": "id 必填（cand1 / cand2 / …）"}
        cdir = api.ROOT / "data" / "state" / "candidates" / ("ch%02d" % n)
        src = cdir / (cid + ".md")
        if not src.exists():
            return 404, {"ok": False, "error": "候选不存在：%s" % cid}
        text = src.read_text(encoding="utf-8")
        if not text.strip():
            return 400, {"ok": False, "error": "这个候选是空的（生成时失败了），不能采用"}
        target = _chapter_path(n, _current_layer(n) or "raw")
        if not target.exists():
            return 404, {"ok": False, "error": "第 %d 章没有可覆盖的正文" % n}
        # 依据封条（2026-12-22）：候选是按哪版正文得出的，用当前盘上正文重算。
        # 失配 = 作者在这中间手改过、或稿子换了层 -> 拒绝覆盖，旧候选不能硬套。
        from utils import best_of_n as bon
        basis_ok, basis_msg = bon.verify_apply_basis(n, target, root=api.ROOT)
        if not basis_ok:
            return 409, {"ok": False, "code": "candidate_basis_stale",
                         "n": n, "id": cid, "error": basis_msg}
        backup = _backup(n, target)
        target.write_text(text, encoding="utf-8")
        # 记一笔“作者最终选了哪版”，与自动择优的 chosen 分开记（人的选择覆盖机器选择）
        meta_p = cdir / "result.json"
        if meta_p.exists():
            try:
                meta = json.loads(meta_p.read_text(encoding="utf-8"))
                meta["applied_by_author"] = cid
                # 作者明确采用这一版后，基线推进到刚写回的正文；仍可在候选间切换，
                # 但随后手改正文会再次失配（下一次采用 409）。
                meta["apply_basis"] = bon.build_apply_basis(
                    n, target, cid, root=api.ROOT)
                meta_p.write_text(json.dumps(meta, ensure_ascii=False, indent=2),
                                  encoding="utf-8")
            except (OSError, ValueError):
                pass
        return 200, {"ok": True, "n": n, "id": cid, "backup": backup,
                     "words": _count_words(text),
                     "message": "已采用 %s（旧稿备份：%s）" % (cid, backup)}
    except Exception as e:                                   # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_chapters_annotations(h):
    """`GET /chapters/annotations?n=3&layer=refined` —— 段落批注 + 漂移判定（B5）。

    为什么要重新定位：批注存的是“引用原文 + 段落号 + 前后文指纹”，
    正文一改，光靠段落号就会指到别的段落。这里每次读都按当前正文重定位：
    命中原文 → 更新段落号；只有前后文对上 → 标 `drift`（这一段被改过）；
    都对不上 → `status="missing"`（界面标红，说清原句已不在）。
    """
    try:
        from utils import annotations as ann
        qs = h._query()
        try:
            n = int((qs.get("n") or ["0"])[0])
        except (TypeError, ValueError):
            return 400, {"ok": False, "error": "n 必填且为章节号"}
        layer = (qs.get("layer") or [""])[0] or (_current_layer(n) or "refined")
        if layer not in LAYERS:
            return 400, {"ok": False, "error": "layer 须为 raw / checked / refined"}
        p = _chapter_path(n, layer)
        paras = None
        if p.exists():
            paras = ann.split_paragraphs(p.read_text(encoding="utf-8"))
        return 200, ann.list_for_chapter(api.ROOT, n, paras)
    except Exception as e:                                   # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_chapters_annotations_set(h, body):
    """`POST /chapters/annotations {n, action, ...}` —— 挂注 / 标已处理 / 删除（B5）。

    action:
      - `add`：{n, para_index, note, layer?} —— 记下引用原文与相邻指纹；
      - `resolve`：{n, id} —— 标“已处理”（保留留痕，不删）；
      - `reopen`：{n, id} —— 拉回“未收口”（2026-11-20）。收口可能是系统按“你采用了候选”
        自动做的，作者常在采用之后才看出“这版只对了一半”，没有重开就只能删了重记、时间线全丢；
      - `delete`：{n, id} —— 写错了才用。

    不设 GUI-only：批注是**作者的笔记**，不是改稿动作（不碰正文一个字）；
    Agent 代记一条批注不会让书稿变形，但也别指望它替你判断哪条该处理 ——
    `resolve` 同样放行（只是标记状态，正文不变）。
    """
    try:
        from utils import annotations as ann
        body = body or {}
        try:
            n = int(body.get("n"))
        except (TypeError, ValueError):
            return 400, {"ok": False, "error": "n 必填且为章节号"}
        if n < 1:
            return 400, {"ok": False, "error": "n 必填且为章节号"}
        action = str(body.get("action") or "").strip()
        if action == "add":
            layer = str(body.get("layer") or "").strip() or (_current_layer(n) or "refined")
            if layer not in LAYERS:
                return 400, {"ok": False, "error": "layer 须为 raw / checked / refined"}
            p = _chapter_path(n, layer)
            if not p.exists():
                return 404, {"ok": False, "error": "第 %d 章的%s还没生成" % (n, _layer_label(layer))}
            paras = ann.split_paragraphs(p.read_text(encoding="utf-8"))
            try:
                item = ann.add(api.ROOT, n, body.get("note"), body.get("para_index"),
                               paras, layer=layer)
            except ValueError as e:
                return 400, {"ok": False, "error": str(e)}
            return 200, {"ok": True, "annotation": item, "message": "已记下这条批注"}
        if action in ("resolve", "reopen", "delete"):
            aid = str(body.get("id") or "").strip()
            if not aid:
                return 400, {"ok": False, "error": "id 必填"}
            fn = {"resolve": ann.resolve, "reopen": ann.reopen,
                  "delete": ann.remove}[action]
            done = fn(api.ROOT, n, aid)
            if not done:
                return 404, {"ok": False, "error": "没有这条批注：%s" % aid}
            msg = {"resolve": "已标记为处理完", "reopen": "已重新打开（回到未收口）",
                   "delete": "已删除"}[action]
            return 200, {"ok": True, "id": aid, "message": msg}
        return 400, {"ok": False,
                     "error": "action 须为 add / resolve / reopen / delete（收到 %r）" % action}
    except Exception as e:                                   # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


ROUTES = (
    ("GET", "/chapters/layers", handle_chapters_layers),
    ("GET", "/chapters/content", handle_chapters_content),
    ("GET", "/chapters/candidates", handle_chapters_candidates),
    ("POST", "/chapters/candidates/apply", handle_chapters_candidates_apply),
    ("GET", "/chapters/annotations", handle_chapters_annotations),
    ("POST", "/chapters/annotations", handle_chapters_annotations_set),
    ("GET", "/chapters/rerun/plan", handle_chapters_rerun_plan),
    ("POST", "/chapters/save", handle_chapters_save),
    ("GET", "/chapters/dispatch", handle_chapters_dispatch),
    ("POST", "/chapters/dispatch", handle_chapters_dispatch_set),
    ("POST", "/chapters/rewrite", handle_chapters_rewrite),
    ("POST", "/chapters/rerun", handle_chapters_rerun),
)
