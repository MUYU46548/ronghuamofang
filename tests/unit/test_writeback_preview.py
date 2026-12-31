# -*- coding: utf-8 -*-
"""成品回写 · 起批前路径预检（2026-12-31）。

钉什么：界面点“浏览…”选完路径后，预览里显示的必须是真东西且与起批同一批判据。
  P1 全填：Word 章数/段数/字数、模板份数与坏模板点名、库内已有词条数与索引页数、
     沙盒落点（按 writeback.local.yaml）；can_create=true。
  P2 空参：不报错，只回本机默认（供向导预填）。
  P3 缺目录 / 缺文件 / 非 .docx / 模板空目录 → 对应字段 block，can_create=false。
  P4 沙盒落正典目录 / 越界 → block；没配 canonical_dirs → vault warn（不冒充扫过）。
  P5 只读：预检前后库哈希不变、不产生 data/writeback、不调模型。

用法：python tests/unit/test_writeback_preview.py
"""
import io
import shutil
import sys
import tempfile
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests" / "fixtures"))

from utils import setting_writeback as wb                    # noqa: E402
from writeback_fixture import StubClient, hash_tree, make_workspace  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  → " + str(detail)[:220]) if detail else ""))


def by_field(out, field, level=None):
    return [p for p in out.get("problems") or []
            if p.get("field") == field and (level is None or p.get("level") == level)]


def test_full_preview():
    print("=== 1. 全填：预览摊开真内容 ===")
    tmp = Path(tempfile.mkdtemp(prefix="nf_wb_preview_full_"))
    try:
        ws = make_workspace(tmp, with_broken=True)
        before = hash_tree([ws["vault"]])
        out = wb.preview_batch_inputs(ws["root"], str(ws["docx"]), str(ws["templates"]),
                                      str(ws["vault"]), "", "雾港纪年")
        check("全填且只坏一份模板（warn）仍可起批", out["can_create"] is True, out["problems"])
        d = out["docx"]
        check("成品 Word：文件名 / 体积 / 书名兜底",
              d["name"] == "无名的网格.docx" and d["bytes"] > 0
              and d["book_guess"] == "无名的网格", d)
        check("成品 Word：真读出 2 章 / 7 段 / 字数 >0",
              len(d["chapters"]) == 2 and d["paragraph_count"] == 7 and d["chars"] > 0, d)
        tp = out["template_dir"]
        check("模板目录：列出 3 份并点名解析不了的那份",
              tp["count"] == 3
              and sorted(tp["bad"]) == ["坏模板.md"]
              and any(t["name"] == "角色模板.md" for t in tp["templates"]), tp)
        check("模板 warn 写进 problems 且不是 block",
              len(by_field(out, "template_dir", "warn")) == 1
              and not by_field(out, "template_dir", "block"), out["problems"])
        v = out["vault"]
        check("知识库：已有词条 3 条 / 配置的两个扫描目录都在 / 索引页 1",
              v["entries"] == 3
              and sorted(v["canonical_found"]) == ["canon-a", "canon-b"]
              and v["index_pages"] == 1, v)
        sb = out["sandbox"]
        check("沙盒落点按本地配置 + 书名算出",
              sb["ready"] and sb["book"] == "雾港纪年"
              and sb["subdir"] == "ai-sandbox/writeback"
              and Path(sb["book_dir"]).name == "雾港纪年"
              and "ai-sandbox" in sb["book_dir"], sb)
        check("本机默认被如实回报（has_local_config / 扫描目录）",
              out["defaults"]["has_local_config"] is True
              and out["defaults"]["sandbox_subdir"] == "ai-sandbox/writeback"
              and out["defaults"]["canonical_dirs"] == ["canon-a", "canon-b"])
        check("预检只读：库哈希不变、不产生 data/writeback",
              hash_tree([ws["vault"]]) == before
              and not (ws["root"] / "data" / "writeback").exists())

        # 书名留空 → 沙盒用 Word 文件名
        out2 = wb.preview_batch_inputs(ws["root"], str(ws["docx"]), str(ws["templates"]),
                                       str(ws["vault"]))
        check("书名留空：沙盒目录取 Word 文件名",
              out2["sandbox"]["book"] == "无名的网格"
              and Path(out2["sandbox"]["book_dir"]).name == "无名的网格", out2["sandbox"])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_empty_params():
    print("=== 2. 空参：只回本机默认，路径字段一个都不假装 ===")
    tmp = Path(tempfile.mkdtemp(prefix="nf_wb_preview_empty_"))
    try:
        ws = make_workspace(tmp)
        out = wb.preview_batch_inputs(ws["root"])
        check("空参 ok 但不允许起批", out["ok"] is True and out["can_create"] is False)
        check("空参不报 block", not any(p["level"] == "block" for p in out["problems"]))
        check("回传默认沙盒 / 扫描目录 / 本地配置存在",
              out["defaults"]["sandbox_subdir"] == "ai-sandbox/writeback"
              and out["defaults"]["canonical_dirs"] == ["canon-a", "canon-b"]
              and out["defaults"]["has_local_config"] is True, out["defaults"])
        check("没填 Word / 模板 / 库时不假装已读",
              out["docx"]["given"] is False and out["template_dir"]["exists"] is False
              and out["vault"]["exists"] is False and out["sandbox"]["ready"] is False)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_blocks():
    print("=== 3. 反例：缺文件 / 缺目录 / 非 .docx / 空模板目录 / 沙盒越界 ===")
    tmp = Path(tempfile.mkdtemp(prefix="nf_wb_preview_bad_"))
    try:
        ws = make_workspace(tmp)
        root, docx, tpl, vault = ws["root"], ws["docx"], ws["templates"], ws["vault"]

        out = wb.preview_batch_inputs(root, str(tmp / "nope.docx"), str(tpl), str(vault))
        check("缺 Word 文件 → docx_path block",
              out["can_create"] is False and by_field(out, "docx_path", "block")
              and "找不到" in by_field(out, "docx_path", "block")[0]["message"])

        txt = tmp / "只是文本.txt"
        txt.write_text("不是 Word", encoding="utf-8")
        out = wb.preview_batch_inputs(root, str(txt), str(tpl), str(vault))
        check("非 .docx → docx_path block",
              out["can_create"] is False and by_field(out, "docx_path", "block")
              and "不是 .docx" in by_field(out, "docx_path", "block")[0]["message"])

        out = wb.preview_batch_inputs(root, str(docx), str(tmp / "no_tpl"), str(vault))
        check("缺模板目录 → template_dir block",
              out["can_create"] is False and by_field(out, "template_dir", "block"))

        empty_tpl = tmp / "empty_tpl"
        empty_tpl.mkdir()
        out = wb.preview_batch_inputs(root, str(docx), str(empty_tpl), str(vault))
        check("模板目录里没有 .md → template_dir block",
              out["template_dir"]["count"] == 0
              and by_field(out, "template_dir", "block")
              and out["can_create"] is False)

        out = wb.preview_batch_inputs(root, str(docx), str(tpl), str(tmp / "no_vault"))
        check("缺知识库目录 → vault block",
              out["can_create"] is False and by_field(out, "vault", "block"))

        out = wb.preview_batch_inputs(root, str(docx), str(tpl), str(vault),
                                      "canon-a", "雾港纪年")
        check("沙盒落进正典目录 → sandbox_subdir block",
              out["can_create"] is False and by_field(out, "sandbox_subdir", "block")
              and "正典" in by_field(out, "sandbox_subdir", "block")[0]["message"])

        out = wb.preview_batch_inputs(root, str(docx), str(tpl), str(vault),
                                      "../outside", "雾港纪年")
        check("沙盒越界出库 → sandbox_subdir block",
              out["can_create"] is False and by_field(out, "sandbox_subdir", "block"))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_no_local_config():
    print("=== 4. 没配 writeback.local.yaml：不冒充扫过 ===")
    tmp = Path(tempfile.mkdtemp(prefix="nf_wb_preview_nocfg_"))
    try:
        ws = make_workspace(tmp)
        (ws["root"] / "config" / "writeback.local.yaml").unlink()
        out = wb.preview_batch_inputs(ws["root"], str(ws["docx"]), str(ws["templates"]),
                                      str(ws["vault"]))
        check("has_local_config=false 且默认沙盒回落通用默认",
              out["defaults"]["has_local_config"] is False
              and out["defaults"]["sandbox_subdir"] == wb.DEFAULT_SANDBOX_SUBDIR,
              out["defaults"])
        check("缺扫描目录配置 → vault warn（带“整个知识库”）",
              any("整个知识库" in p["message"] for p in by_field(out, "vault", "warn")),
              out["problems"])
        check("没配扫描目录时已有词条按全库计数（至少含正典 3 条）",
              out["vault"]["entries"] >= 3, out["vault"]["entries"])
        check("沙盒仍可算出（通用默认目录），can_create 仍 true",
              out["sandbox"]["ready"] and out["sandbox"]["subdir"] == wb.DEFAULT_SANDBOX_SUBDIR
              and out["can_create"] is True, out["problems"])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_release_progress():
    print("=== 5. 放行进度：界面轮询读得到，结束/失败不残留 ===")
    tmp = Path(tempfile.mkdtemp(prefix="nf_wb_progress_"))
    try:
        ws = make_workspace(tmp)
        m = wb.create_batch(ws["root"], str(ws["docx"]), str(ws["templates"]),
                            book_name="雾港纪年", vault=str(ws["vault"]),
                            sandbox_subdir="", client=StubClient())
        bdir = ws["root"] / "data" / "writeback" / m["batch_id"]
        check("未放行时没有放行进度文件",
              not (bdir / "release_progress.json").exists()
              and wb.batch_view(ws["root"], m["batch_id"]).get("release_progress") == {})
        pfile = bdir / "release_progress.json"
        pfile.write_text('{"active": true, "done": 1, "total": 3, "current": "某某"}',
                         encoding="utf-8")
        view = wb.batch_view(ws["root"], m["batch_id"])
        check("batch_view 把进行中的放行进度带给轮询界面",
              view.get("release_progress", {}).get("done") == 1
              and view.get("release_progress", {}).get("total") == 3
              and view.get("release_progress", {}).get("current") == "某某")
        m2 = wb.release_batch(ws["root"], m["batch_id"], client=StubClient())
        check("放行成功后进度文件清掉（不留下假进行中）",
              m2.get("released") is True and not pfile.exists()
              and wb.batch_view(ws["root"], m["batch_id"]).get("release_progress") == {})
        # 失败：看后面另起一批（已放行的批次不能再放行）
        m3 = wb.create_batch(ws["root"], str(ws["docx"]), str(ws["templates"]),
                             book_name="二批", vault=str(ws["vault"]),
                             sandbox_subdir="", client=StubClient())
        bdir3 = ws["root"] / "data" / "writeback" / m3["batch_id"]
        pfile3 = bdir3 / "release_progress.json"
        try:
            wb.release_batch(ws["root"], m3["batch_id"], client=StubClient(fail=True))
            check("失败放行必须抛错", False)
        except Exception:
            pass
        check("放行失败后进度文件清掉、批次仍未放行",
              not pfile3.exists()
              and wb.batch_view(ws["root"], m3["batch_id"]).get("released") is False)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    test_full_preview()
    test_empty_params()
    test_blocks()
    test_no_local_config()
    test_release_progress()
    print("\n结果：PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    if FAIL:
        print("失败项：" + "；".join(FAIL))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
