# -*- coding: utf-8 -*-
"""POST 杂项域：不属于其它域的写端点。

放这里的判据是“**没有同类**”——一旦某类端点超过 3 个，就应当另开一个域模块
（像 models / outline / materials 那样）。这个模块存在的意义是给零散端点一个
明确归宿，而不是让它们堆在 `nf_api.py` 的 elif 链里。

当前成员：
- `/export/markdown`  分卷导出 Markdown（P3 多平台发布；2026-10-17 起支持
  `include_frontmatter`，并修复 GUI 传 book_name=null 造出“None_markdown”目录）
- `/export/word`      导出 Word 成品（2026-10-17 复盘 P0：导出面板“双格式”此前
  是假选项——只出 Markdown。现复用 stage7 的合并+模板转换，同步执行、不写进度）

## 为什么 `per_vol` 要在入口处转 int

`body.get("per_vol")` 可能来自 JSON（int）也可能来自表单（str）。
在**这里**转而不是在 `stage8_markdown_export` 里转，是因为
“HTTP 层负责把外部输入规整成域函数要的类型”是更清晰的边界；
导出模块不该关心自己是被 HTTP 调的还是被 CLI 调的。
"""
import nf_api as api
from datetime import datetime
from utils.file_io import read_text


_CHAP_DIRS = ("refined", "checked", "raw")
_STALE_TOLERANCE = 0.5      # 秒。Windows 时间戳精度足够，留一点余量防同秒误判


def _chapter_sources():
    """每章**实际被采用**的源文件（键=文件名，值=mtime）。

    规则必须与 `stage7_convert.merge_book` 一致：refined > checked > raw，**逐章**取。
    不一致就会误报：比如 raw/03.md 比成品新，但成品用的是 refined/03.md（更旧）——
    按"三个目录里最新"算会天天报过期，用户两天就不看了。
    """
    root = api.ROOT / "data" / "chapters"
    picked = {}
    for d in _CHAP_DIRS:
        p = root / d
        if not p.is_dir():
            continue
        try:
            files = sorted(p.glob("*.md"))
        except OSError:
            continue
        for f in files:
            picked.setdefault(f.name, f)          # 先到先得 = 优先级高的赢
    out = {}
    for name, f in picked.items():
        try:
            out[name] = f.stat().st_mtime
        except OSError:
            pass
    return out


def _stale_info(done_mtime):
    """成品比源稿旧吗？返回过期详情（零 token，只比 mtime）。

    ## 为什么需要它（2026-11-02，不可用清单第 9 条）

    用户原话的意思是：**改了正文，`output/*.docx` 不会告诉你它已经旧了。**
    全书只有判定报告有 `stale` 标记，成品侧什么都没有 —— 于是"我改完了"
    和"成品是三天前的"可以同时成立，而界面一声不响。

    判据只看事实：**成品 mtime 之后有没有被改过的采用稿**。
    """
    if not done_mtime:
        return None
    srcs = _chapter_sources()
    newer = sorted(n for n, mt in srcs.items() if mt > done_mtime + _STALE_TOLERANCE)
    # 合并产物（book.md）也参与判定：它更新但没重新导出，同样意味着成品旧了
    merged_newer = False
    merged = api.ROOT / "data" / "merged" / "book.md"
    try:
        merged_newer = (merged.is_file()
                        and merged.stat().st_mtime > done_mtime + _STALE_TOLERANCE)
    except OSError:
        pass
    if not newer and not merged_newer:
        return None
    parts = []
    if newer:
        parts.append("源稿已改 %d 章（%s）" % (len(newer), "、".join(newer[:5])))
    if merged_newer:
        parts.append("合并稿 book.md 已更新，成品未重新生成")
    return {
        "stale": True,
        "stale_count": len(newer) + (1 if merged_newer else 0),
        "stale_chapters": newer[:20],
        "stale_note": "；".join(parts) + " —— 你手上的不是最新稿",
    }


def _export_history_items():
    """扫 output/ 得出“导出过什么”（零 token、只读盘上事实）。

    ## 为什么不能靠"谁调用了导出端点"来记（2026-10-26，用户第 10 条）

    用户原话：“阶段8已经跑完了，暂无导出记录，过于幽默。由此可见整个 GUI 和
    程序本体是极度割裂的”。真实原因是导出记录只存在于前端内存 ref，且只在
    **走导出面板**时 unshift —— orchestrator 跑阶段 8、Agent 调 CLI、重开页面，
    三种情况都会让它变空。界面于是对着一个装满产物的 output/ 说"暂无记录"。

    判据改成：**output/ 里有什么就说什么** —— 不管是谁、从哪条通道产出的。
    """
    out_dir = api.ROOT / "output"
    items = []
    if not out_dir.is_dir():
        return items
    for p in sorted(out_dir.iterdir()):
        try:
            st = p.stat()
        except OSError:
            continue
        item = {
            "name": p.name,
            "path": str(p),
            "mtime": st.st_mtime,
            "mtime_text": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"),
        }
        # 相对 ROOT 的路径：Electron 的 open-artifact 走白名单校验 + resolveExisting，
        # 传相对路径最稳（绝对路径在 --root 场景下可能落在白名单外被拒）。
        try:
            item["rel"] = str(p.relative_to(api.ROOT)).replace("\\", "/")
        except ValueError:
            item["rel"] = p.name
        if p.is_dir() and p.name.lower().endswith("_markdown"):
            try:
                vols = [q for q in p.iterdir() if q.is_file()
                        and q.name.lower().endswith(".md")]
            except OSError:
                vols = []
            # 目录 mtime 不随目录内文件变化，取卷文件的 mtime 最大值作为"成品时间"
            done = max([q.stat().st_mtime for q in vols], default=st.st_mtime)
            item.update({"kind": "markdown", "files": len(vols), "chars": 0,
                         "mtime": done,
                         "mtime_text": datetime.fromtimestamp(done).strftime("%Y-%m-%d %H:%M")})
            item.update(_stale_info(done) or {"stale": False})
            items.append(item)
        elif p.suffix.lower() == ".docx":
            item.update({"kind": "word", "files": 1,
                         "chars": 0, "size": st.st_size})
            item.update(_stale_info(st.st_mtime) or {"stale": False})
            items.append(item)
    items.sort(key=lambda x: x.get("mtime") or 0, reverse=True)
    return items


def handle_exports_history(h):
    """`GET /exports/history` —— 最近导出（**盘上事实**，不依赖谁调用过导出）。

    对应用户第 10 条：“阶段8已经跑完了，暂无导出记录”。阶段 8 由 orchestrator
    跑，不经过导出面板，所以前端那份内存记录永远是空的。这里直接扫 output/。
    """
    try:
        items = _export_history_items()
        return 200, {
            "ok": True,
            "items": items,
            "count": len(items),
            "note": ("读的是 output/ 目录的实际内容（含 orchestrator 跑阶段 7/8 的产物），"
                     "与“本次会话里点过导出按钮”无关。"),
        }
    except Exception as e:                                   # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_export_markdown(h, body):
    """Markdown 分卷导出。

    `per_vol` 缺省 5 章一卷。`book_name` 缺省时由 stage8 回退 project.yaml 的
    book.name（**不再**让 null 直通成“None_markdown”目录）。返回 `(200, {...})`
    或 `(400, {...})`——“导出失败”是**业务**结果（比如还没写章节），不是服务器
    错误，所以走 400 而不是 500。
    """
    try:
        import stage8_markdown_export as s8
        per_vol = int(body.get("per_vol") or 5)
        book_name = body.get("book_name") or None
        ok, msg, path = s8.export_markdown(book_name=book_name,
                                           chapters_per_vol=per_vol,
                                           include_frontmatter=bool(body.get("include_frontmatter")))
        return (200 if ok else 400), {"ok": ok, "message": msg, "path": path}
    except Exception as e:                                  # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


def handle_export_word(h, body):
    """Word 成品导出（导出面板“仅 Word / 双格式”分支）。

    复用 stage7 的 `merge_book` + `md_to_docx`，**不写 progress、不打快照** ——
    导出是用户的即时动作，不是流水线阶段；progress 语义仍归 orchestrator 跑
    stage7 时负责。无章节可合并按业务失败返回 400（不是 500）。
    """
    try:
        import stage7_convert as s7
        from utils.config_io import load_config_yaml
        from utils.project_config import get_project_config
        from utils.export_check import (check_merged_md, check_template,
                                        check_docx_output,
                                        build_export_receipt,
                                        write_export_receipt)

        proj = get_project_config() or {}
        book = proj.get("book", {})
        book_name = (body.get("book_name") or book.get("name") or "").strip() or "未命名"
        author = book.get("author", "") or ""
        sys_cfg = load_config_yaml(str(api.ROOT / "config" / "system.yaml")) or {}
        page_break = bool((sys_cfg.get("chapter") or {}).get("page_break", True))
        # 与 stage7.run_stage 共用同一个解析（含“未配置→出厂保底模板”与
        # “配置了但文件缺失→报错停下”两条口径，不能在两个入口各写一份）
        template_path, tmpl_src = s7.resolve_template(book, root=api.ROOT)
        if tmpl_src == "factory":
            print("[export/word] book.word_template 未配置 → 使用出厂保底模板：%s"
                  % template_path)
        elif tmpl_src == "none":
            print("[export/word] ⚠ book.word_template 未配置且出厂保底模板缺失"
                  " → 退回硬编码样式（版式不是用户模板）")

        out_dir = api.ROOT / "output"
        out_dir.mkdir(parents=True, exist_ok=True)
        book_md = api.ROOT / "data" / "merged" / "book.md"
        n = s7.merge_book(api.ROOT / "data" / "chapters" / "refined",
                          api.ROOT / "data" / "chapters" / "checked",
                          api.ROOT / "data" / "chapters" / "raw",
                          book_md, book_name)

        # ---- 导出前校验（与流水线 stage7 同一套判据）：不过关不出文件 ----
        # 导出面板这条路以前直连 merge+docx，绕过了 stage7.run_stage 里挂的
        # 三层校验 —— 界面导出的成品不经任何拦截（2026-10-23 抓出）。
        # 修法：同一份 utils/export_check 判据在这里再挂一遍，不另写判据。
        expect = int(book.get("chapters", 0) or 0) or None
        md_text = read_text(book_md)
        md_errs, md_warns = check_merged_md(md_text, expect_chapters=expect)
        # 回归锚 / 作者原句锁定（P0-3 第一刀）：与 stage7 / quality_checklist 同一把尺
        try:
            from utils import anchor_guard as _anchor
            _ar = _anchor.check_book(api.ROOT)
            if _ar.get("active"):
                if _ar.get("ok"):
                    print("[export/word] " + _anchor.summary(_ar))
                else:
                    _its = _ar.get("issues") or []
                    for _it in _its[:8]:
                        md_errs.append("回归锚/原句锁定：" + str(_it.get("detail") or ""))
                    if len(_its) > 8:
                        md_errs.append("回归锚/原句锁定：另有 %d 项（见 nfctl anchors）"
                                       % (len(_its) - 8))
            else:
                print("[export/word] " + _anchor.summary(_ar))
        except Exception as _e:                            # noqa: BLE001
            md_errs.append("回归锚/原句锁定检查没跑起来（%s: %s）—— 不当作通过"
                           % (type(_e).__name__, str(_e)[:120]))
        tmpl_errs, tmpl_warns = ([], [])
        if template_path is not None:
            tmpl_errs, tmpl_warns = check_template(template_path)
        for w in md_warns + tmpl_warns:
            print(f"[export/word] 导出警告：{w}")
        all_errs = md_errs + tmpl_errs
        if all_errs:
            _named = "；".join(all_errs[:3]) + ("…" if len(all_errs) > 3 else "")
            return 400, {"ok": False,
                         "error": f"导出前校验未通过（{len(all_errs)} 项）—— 未出文件：{_named}",
                         "details": all_errs}

        # dotx→docx 转换缓存目录钉到项目根（stage7 里是 CWD 相对路径，API 进程 CWD 不一定是项目根）
        s7.TEMPLATE_CACHE = api.ROOT / "data" / "tmp" / "template_cache"
        from utils import punct_fix as _pf
        pf_opts = _pf.load_config(sys_cfg)
        if pf_opts["enabled"] and pf_opts.get("extra_literal"):
            md_text, _lit = _pf.apply_literal(md_text, pf_opts["extra_literal"])
        docx_path = out_dir / f"{book_name}_完整版.docx"
        watermark_text = (book.get("watermark_text") or "").strip()
        s7.md_to_docx(md_text, docx_path, book_title=book_name,
                      author=author, template_path=str(template_path) if template_path else None,
                      page_break=page_break, watermark_text=watermark_text)
        if not docx_path.exists() or docx_path.stat().st_size == 0:
            return 500, {"ok": False, "error": "docx 未生成或为空"}
        # 成品标点字体修复（与 stage7 同一实现；不另写规则）
        if pf_opts["enabled"]:
            _res = _pf.fix_docx(docx_path, pf_opts)
            if not _res["ok"]:
                print("[export/word] 标点修复未执行：%s" % _res["error"])
            else:
                _blocked, _why = _pf.should_block(_res["report"], pf_opts)
                if _blocked:
                    try:
                        docx_path.unlink()
                    except Exception:                        # noqa: BLE001
                        pass
                    return 400, {"ok": False,
                                 "error": f"成品标点未通过（{_why}）—— 残次成品已删除"}

        # ---- 导出后校验（成品层）：不过就删文件 ----
        out_errs, out_warns = check_docx_output(docx_path, md_text=md_text)
        for w in out_warns:
            print(f"[export/word] 成品警告：{w}")
        if out_errs:
            try:
                docx_path.unlink()
            except Exception:                                # noqa: BLE001
                pass
            _named = "；".join(out_errs[:3]) + ("…" if len(out_errs) > 3 else "")
            return 400, {"ok": False,
                         "error": f"成品校验未通过（{len(out_errs)} 项）—— 残次品已删除：{_named}",
                         "details": out_errs}
        _rc = build_export_receipt(
            book_name, docx_path, md_text=md_text, errors=[],
            warnings=list(md_warns + tmpl_warns + out_warns),
            extra={"chapters": n})
        _rcp = write_export_receipt(api.ROOT, _rc)
        _action_rcp = None
        try:
            from utils import action_receipt as _ar
            from utils import canonical_doc as _cd
            _cp, _cm = _cd.write_manifest(api.ROOT)
            _ar_r = _ar.record_export(
                api.ROOT, book_name, docx_path, md_text=md_text,
                gate={"ok": True, "errors": [],
                      "warnings": list(md_warns + tmpl_warns + out_warns)},
                operator="GUI 导出", meta={"chapters": n, "export_receipt": str(_rcp),
                                         "canonical": str(_cp),
                                         "book_sha256": _cm.get("book_sha256")})
            _action_rcp = _ar_r.get("path")
        except Exception as _ae:                             # noqa: BLE001
            print("[export/word] 动作回执未写（导出仍成功）：%s: %s"
                  % (type(_ae).__name__, str(_ae)[:140]))
        return 200, {"ok": True, "message": f"已导出 {n} 章 → {docx_path}",
                     "path": str(docx_path), "chapters": n,
                     "receipt": str(_rcp),
                     "action_receipt": _action_rcp,
                     "sha256": _rc["docx"]["sha256"]}
    except FileNotFoundError as e:                          # 章节目录不存在/为空 = 业务结果
        return 400, {"ok": False, "error": str(e)}
    except Exception as e:                                  # noqa: BLE001
        return 500, {"ok": False, "error": type(e).__name__ + ": " + str(e)[:200]}


# 本模块负责的端点（供自检与文档）
ROUTES = (
    ("GET", "/exports/history", handle_exports_history),
    ("POST", "/export/markdown", handle_export_markdown),
    ("POST", "/export/word", handle_export_word),
)
