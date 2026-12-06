# -*- coding: utf-8 -*-
"""成品标点修复自检（`utils.punct_fix` + `utils.docx_punct` + stage7 接线，不调模型）。

作者 2026-12-06 的原话：

> “防止 AI 瞎搞标点，而且前面的判据全没抓出来，相当于最后阶段的成品把关。
>  标点偏好和规则可以用户自定义，但我们提供的脚本是默认方案。默认启用状态。”

本用例守七件事：

1. **默认开**：不写配置时 `enabled=True`（用户写 false 才关）；
2. 配置覆盖：`fix_font / font / on_unbalanced / extra_literal` 都能覆盖，非法值回落默认；
3. 追加规则是**字面、按顺序**替换，并报每条次数；
4. 真 docx：半角引号 / 直角引号 / `...` / 单破折号 → 中文标点（只动标点）；
5. **幂等**：洗第二遍 `changed=False`、不写盘；
6. `fix_font=False` 时一个字体都不补（原来是假开关：`--no-font` 仍会补字体）；
7. `on_unbalanced=fail` 且有残留时算失败（`should_block`）；stage7 真的接了这条闸。

专名纪律：夹具全部自造。
用法：python tests/unit/test_punct_fix.py
"""
import io
import json
import sys
import tempfile
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))

from utils import punct_fix  # noqa: E402

PASS, FAIL = [], []
LQ, RQ = chr(0x300c), chr(0x300d)          # 直角引号（不在本文件写字面量，免得撞 H1）


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  → " + str(detail)[:220]) if detail else ""))


def make_docx(path):
    from docx import Document

    doc = Document()
    doc.add_paragraph('他说“不”——不对，原文是半角：他说"走吧"，然后走了...')
    doc.add_paragraph("她笑了—然后转身，一句话也没说。")
    doc.add_paragraph("档案写的是%s一击必杀%s，后面还有一句。" % (LQ, RQ))
    doc.save(str(path))
    return path


def texts(path):
    from docx import Document

    return [p.text for p in Document(str(path)).paragraphs]


def main():
    # ---------- 1. 默认开 ----------
    print("== 1. 默认开 ==")
    opts = punct_fix.load_config({})
    print("    defaults=%s" % {k: opts[k] for k in ("enabled", "fix_font", "on_unbalanced")})
    check("不写配置时默认启用", opts["enabled"] is True)
    check("默认修字体", opts["fix_font"] is True)
    check("默认配不平时只警告", opts["on_unbalanced"] == "warn")
    check("默认没有追加规则", opts["extra_literal"] == [])

    # ---------- 2. 配置覆盖 ----------
    print("== 2. 配置覆盖 ==")
    o2 = punct_fix.load_config({"output": {"punct_fix": {
        "enabled": False, "fix_font": False, "font": "霞鹜文楷",
        "on_unbalanced": "fail",
        "extra_literal": [{"from": "~~", "to": "～"}, {"from": "", "to": "x"}]}}})
    print("    %s" % {k: o2[k] for k in ("enabled", "fix_font", "font", "on_unbalanced")})
    check("enabled 可关", o2["enabled"] is False)
    check("fix_font 可关", o2["fix_font"] is False)
    check("font 可指定", o2["font"] == "霞鹜文楷")
    check("on_unbalanced 可设 fail", o2["on_unbalanced"] == "fail")
    check("空 from 的规则被丢掉", len(o2["extra_literal"]) == 1, o2["extra_literal"])

    o3 = punct_fix.load_config({"output": {"punct_fix": {"on_unbalanced": "胡说"}}})
    check("非法 on_unbalanced 回落 warn", o3["on_unbalanced"] == "warn", o3["on_unbalanced"])

    # ---------- 3. 追加规则 ----------
    print("== 3. 追加规则（字面、按顺序）==")
    txt, counts = punct_fix.apply_literal("甲乙~~丙~丁", [{"from": "~~", "to": "～"},
                                                        {"from": "~", "to": "·"}])
    print("    %s / %s" % (txt, counts))
    check("先整串再短串（顺序敏感）", txt == "甲乙～丙·丁", txt)
    check("每条都报次数", counts.get("~~") == 1 and counts.get("~") == 1, counts)

    # ---------- 4. 真 docx：只动标点 ----------
    print("== 4. 真 docx 洗形态 ==")
    with tempfile.TemporaryDirectory() as td:
        p = make_docx(Path(td) / "书稿.docx")
        before = texts(p)
        res = punct_fix.fix_docx(p, punct_fix.load_config({}))
        print("    ok=%s changed=%s" % (res["ok"], getattr(res["report"], "changed", None)))
        check("清洗成功", res["ok"] is True, res.get("error"))
        rep = res["report"]
        after = texts(p)
        check("半角双引号 → “”", '"' not in after[0] and "“" in after[0], after[0])
        check("三个点 → ……", "……" in after[0], after[0])
        check("单破折号 → ——", "——" in after[1], after[1])
        check("直角引号 → “”", LQ not in after[2] and "“" in after[2], after[2])
        check("汉字一个没动",
              "他说" in after[0] and "她笑了" in after[1] and "档案写的是" in after[2],
              after)
        check("report 记了改写段数", rep.changed_paragraphs >= 3, rep.changed_paragraphs)
        check("report 有各类型计数", bool(rep.counts), rep.counts)
        print("    summary=%s" % punct_fix.summary(rep))

        # ---------- 5. 幂等 ----------
        print("== 5. 幂等 ==")
        m1 = p.stat().st_mtime_ns
        res2 = punct_fix.fix_docx(p, punct_fix.load_config({}))
        check("第二遍 changed=False", res2["report"].changed is False,
              res2["report"].changed)
        check("第二遍不写盘（mtime 不变）", p.stat().st_mtime_ns == m1)
        check("第二遍文本不变", texts(p) == after)

    # ---------- 6. fix_font=False 一个都不补 ----------
    print("== 6. fix_font=False ==")
    with tempfile.TemporaryDirectory() as td:
        p = make_docx(Path(td) / "书稿.docx")
        o = punct_fix.load_config({})
        o["fix_font"] = False
        res = punct_fix.fix_docx(p, o)
        print("    runs_fonted=%s" % getattr(res["report"], "runs_fonted", None))
        check("不补字体（原来是假开关）", res["report"].runs_fonted == 0,
              res["report"].runs_fonted)
        check("形态照样洗", '"' not in texts(p)[0])

    # ---------- 7. on_unbalanced=fail ----------
    print("== 7. 配不平时当失败 ==")
    with tempfile.TemporaryDirectory() as td:
        from docx import Document
        p = Path(td) / "脏稿.docx"
        d = Document()
        d.add_paragraph('只有一个开引号："没有配对')     # 半角单侧：转不了也配不平
        d.save(str(p))
        o = punct_fix.load_config({})
        o["on_unbalanced"] = "fail"
        res = punct_fix.fix_docx(p, o)
        rep = res["report"]
        print("    residual=%s warnings=%s" % (rep.residual, rep.warnings[:2]))
        block, why = punct_fix.should_block(rep, o)
        check("有残留时判失败", block is True, why)
        o2 = punct_fix.load_config({})
        block2, _ = punct_fix.should_block(rep, o2)
        check("默认 warn 时只警告（不判失败）", block2 is False)

    # ---------- 8. stage7 真的接了这条闸 ----------
    print("== 8. stage7 接线 ==")
    src = (REPO / "scripts" / "stage7_convert.py").read_text(encoding="utf-8")
    check("stage7 调了 punct_fix.load_config", "punct_fix as _pf" in src
          or "from utils import punct_fix" in src)
    check("stage7 洗的是刚生成的 docx", "_pf.fix_docx(book_docx" in src)
    check("stage7 配不平时会删成品（fail 才拦）", "_pf.should_block" in src)
    check("默认值来自 punct_fix.DEFAULTS（不散落在 stage7）",
          "DEFAULTS" in (REPO / "scripts" / "utils" / "punct_fix.py").read_text(encoding="utf-8"))

    # ---------- 9. HTTP 域模块（GET/POST） ----------
    print("== 9. 配置端点 ==")
    import nf_api as api_mod
    from nf_api_domains import punct_fix as dom

    class _H:
        def __init__(self, q=None):
            self._q = q or {}

        def _query(self):
            return self._q

    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        (root / "config").mkdir(parents=True)
        (root / "config" / "system.yaml").write_text(
            "# 用户注释要保住\nchapter:\n  target_words: [4000, 7200]\n", encoding="utf-8")
        old_root = api_mod.ROOT
        try:
            api_mod.ROOT = root
            rc, payload = dom.handle_punct_fix_get(_H())
            check("GET 返回 200 且默认开",
                  rc == 200 and payload["current"]["enabled"] is True, (rc, str(payload)[:120]))
            check("GET 报出厂默认", payload.get("defaults", {}).get("enabled") is True)

            rc2, payload2 = dom.handle_punct_fix_set(
                _H(), {"enabled": False, "extra_literal": [{"from": "~", "to": "～"}]})
            check("POST 保存成功", rc2 == 200 and payload2["ok"] is True, (rc2, str(payload2)[:160]))
            text = (root / "config" / "system.yaml").read_text(encoding="utf-8")
            check("写进 output.punct_fix", "punct_fix" in text and "enabled: false" in text, text[-200:])
            check("原有注释没丢", "用户注释要保住" in text)
            rc3, payload3 = dom.handle_punct_fix_get(_H())
            check("回读是 false（定向改写真生效）",
                  payload3["current"]["enabled"] is False, payload3["current"])
            check("追加规则回读一致",
                  payload3["current"]["extra_literal"] == [{"from": "~", "to": "～"}],
                  payload3["current"]["extra_literal"])

            rc4, payload4 = dom.handle_punct_fix_set(_H(), {"on_unbalanced": "胡说"})
            check("非法值 400", rc4 == 400 and payload4["ok"] is False, rc4)
            rc5, payload5 = dom.handle_punct_fix_set(_H(), {"乱写": 1})
            check("未知键 400", rc5 == 400 and payload5["ok"] is False, rc5)
        finally:
            api_mod.ROOT = old_root

    print("\n%d 通过 / %d 失败" % (len(PASS), len(FAIL)))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
