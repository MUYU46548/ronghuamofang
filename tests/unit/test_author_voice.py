# -*- coding: utf-8 -*-
"""P1-1 作者声纹画像判据（2026-12-30）。

覆盖：
  1. 作者已确认文本（作者原稿 / 作者改动 / 作者确认(锁定)）→ 声纹指标、2–3 段凡例、
     positive/negative 样本、高频 3/6-gram；无作者文本 → active=false 且明说原因；
  2. `block()` 注入块带数字约束与凡例（写作任务能看见）；
  3. `analyze_drift()` 同文自比不误报；生成文本超基线 → 逐维 rel/over、6-gram 复读、
     慎用词超基线、ai_voice 疑似；只报告不改文本；
  4. `ai_voice.scan_text(text, profile)`：同一作者文本不触发疑似；生成文本按基线触发；
     不给 profile 时旧行为不变；
  5. `nfctl author-voice --build / --check --json` 可机读、退出码正确；
  6. switch_book ITEMS 含 style（换书随书归档）；stage4 注入函数可拿到块。
"""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           "  → " + str(detail)[:260] if detail else ""))


def _write(path, text):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


P1 = ("雨打在窗台上，屋里静得能听见水声。她把伞靠在门边，抖掉袖口的水，"
      "说：“今天不走了。”老周没抬头，只把炉子往她那边推了推。")
P2 = ("桌上放着一只凉了的碗，碗沿有道旧缺口。她伸手摸了摸，又缩回来。"
      "“你还在等谁？”她问。老周望着窗外的雨，很久才说：“不等了。”")
P3 = ("窗外的雨慢慢小了，檐下还在滴水。她起身去关窗，指尖碰到木框，凉得发疼。"
      "“那盏灯留着吧。”老周在身后说。她嗯了一声，没有回头。")
AUTHOR_BODY = P1 + "\n\n" + P2 + "\n\n" + P3
AUTHOR_TEXT = "## 第1章 起风\n\n" + AUTHOR_BODY
MACHINE_SENT = "她的心中涌起一阵说不清的复杂情绪，仿佛整个世界都在这一刻安静下来。"
NEG_TEXT = "## 第1章 起风\n\n" + AUTHOR_BODY + "\n\n" + MACHINE_SENT


def _build_root():
    tmp = Path(tempfile.mkdtemp(prefix="nf_avoice_"))
    _write(tmp / "data" / "chapters" / "raw" / "01.md", NEG_TEXT)
    _write(tmp / "data" / "chapters" / "checked" / "01.md", AUTHOR_TEXT)
    from utils import provenance as P
    P.record_change(str(tmp), 1, "", AUTHOR_TEXT, P.SOURCE_AUTHOR_ORIGINAL)
    P.record_change(str(tmp), 1, NEG_TEXT, AUTHOR_TEXT, P.SOURCE_AUTHOR_EDIT,
                    old_default=P.SOURCE_MOFANG)
    return tmp


def main():
    from utils import author_voice as AV
    from utils import ai_voice as AIV
    from utils import provenance as P

    tmp = _build_root()
    origin = os.getcwd()
    try:
        print("=== 1. 从作者已确认文本建声纹 ===")
        prof = AV.build_and_save(str(tmp))
        check("作者原稿/改动句 → active=true", prof.get("active") is True,
              prof.get("reason") or prof.get("error"))
        m = prof.get("metrics") or {}
        check("指标有句长/段长/对白比/单句成段/段首重复/对白标签率",
              all(k in m for k in ("avg_sentence_len", "avg_paragraph_len",
                                   "dialogue_ratio", "single_sentence_para_ratio",
                                   "para_opening_repeat_rate", "dialogue_tag_rate")),
              sorted(m))
        check("2–3 段凡例（few-shot）", 2 <= len(prof.get("fewshot") or []) <= 3,
              [len(x["text"]) for x in prof.get("fewshot") or []])
        check("positive 样本是作者句", any("雨打在窗台上" in s
                                         for s in prof.get("positive_samples") or []))
        check("negative 样本是被换掉的机器句",
              any("复杂情绪" in s for s in prof.get("negative_samples") or []),
              prof.get("negative_samples"))
        check("高频 3-gram 有统计", len(m.get("top_3grams") or []) > 0)
        check("慎用词按每千字基线", "然后" in (m.get("cautious_per_k") or {}))
        check("profile 落 data/style/author_voice.json",
              (tmp / "data" / "style" / "author_voice.json").is_file())

        print("\n=== 2. 注入块（写作任务能看见） ===")
        blk = AV.block(str(tmp), build=False)
        check("含作者声纹标题", "## 作者声纹" in blk)
        check("含句长/段长数字约束", "句长：均" in blk and "段长：均" in blk)
        check("含原文凡例", "原文凡例" in blk and "凡例 1" in blk)
        check("负样本不作范文（单独标注）", "被作者换掉的机器句" in blk)

        print("\n=== 3. 基线漂移（只报告不改文本） ===")
        before = (tmp / "data" / "chapters" / "checked" / "01.md").read_bytes()
        same = AV.analyze_drift(str(tmp), AUTHOR_BODY, chapter=1, profile=prof)
        check("同文自比：没有维度超基线", same.get("over") == [],
              [(d["key"], d["rel"]) for d in same.get("drift") or []])
        check("同文自比：无 6-gram 复读", same.get("template_6grams") == [],
              same.get("template_6grams"))
        check("同文自比：无慎用词超基线", same.get("cautious_over") == [],
              same.get("cautious_over"))
        check("同文自比：ai_voice 不触发疑似",
              not (same.get("ai_voice") or {}).get("suspect"),
              (same.get("ai_voice") or {}).get("verdict"))
        after = (tmp / "data" / "chapters" / "checked" / "01.md").read_bytes()
        check("漂移分析不改正文", before == after)

        gen = ("## 第2章\n\n然后他推门进来。然后他坐下。然后他抬头。然后他沉默。"
               "然后他走了。他抬起头看了看窗外的雨。他抬起头看了看窗外的雨。"
               "他抬起头看了看窗外的雨。他抬起头看了看窗外的雨。"
               "她微微皱眉，微微低头，微微叹气，微微笑了。")
        drift = AV.analyze_drift(str(tmp), gen, chapter=2, profile=prof)
        check("生成文本：有维度超基线", len(drift.get("over") or []) >= 1,
              drift.get("over"))
        check("6-gram 复读 >3 次被点名", any(
            x["count"] > 3 for x in drift.get("template_6grams") or []),
            drift.get("template_6grams"))
        check("慎用词超出基线被点名",
              any(x["word"] in ("然后", "微微") for x in drift.get("cautious_over") or []),
              [x["word"] for x in drift.get("cautious_over") or []])
        avp = drift.get("ai_voice") or {}
        check("ai_voice 按作者基线触发疑似",
              avp.get("profile_mode") is True and avp.get("suspect") is True,
              avp.get("verdict"))

        print("\n=== 4. ai_voice 基线模式（旧行为不变） ===")
        plain = AIV.scan_text(AUTHOR_TEXT)
        check("不给 profile → 旧行为（无 profile_mode）", "profile_mode" not in plain)
        auth_scan = AIV.scan_text(AUTHOR_TEXT, profile=prof)
        check("作者文本按自己基线 → 不触发疑似",
              auth_scan.get("suspect") is False, auth_scan.get("verdict"))
        gen_scan = AIV.scan_text(gen, profile=prof)
        check("生成文本按基线 → 命中多类超额",
              gen_scan.get("profile_mode") and
              gen_scan.get("feature_count", 0) >= 2, gen_scan.get("verdict"))

        print("\n=== 5. 无作者文本：不编造 ===")
        empty = Path(tempfile.mkdtemp(prefix="nf_avoice_empty_"))
        try:
            (empty / "data" / "chapters" / "raw").mkdir(parents=True)
            _write(empty / "data" / "chapters" / "raw" / "01.md",
                   "## 第1章\n\n这是一句没有来源的正文。")
            p0 = AV.build_profile(str(empty))
            check("无 provenance → active=false 且说原因",
                  p0.get("active") is False and "作者已确认文本不足" in (
                      p0.get("reason") or ""), p0.get("reason"))
            check("无作者文本 → block 为空串", AV.block(str(empty)) == "")
        finally:
            shutil.rmtree(empty, ignore_errors=True)

        print("\n=== 6. 归档与写作注入/CLI ===")
        import switch_book as SB
        check("switch_book.ITEMS 含 style", "style" in SB.ITEMS)
        try:
            os.chdir(tmp)
            import stage4_writing as S4
            stub = S4._author_voice_block()
            check("stage4 注入函数拿到声纹块", "## 作者声纹" in stub,
                  len(stub))
        finally:
            os.chdir(origin)
        r = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "nfctl.py"),
             "--root", str(tmp), "author-voice", "--build", "--json"],
            capture_output=True, text=True, encoding="utf-8",
            timeout=120, cwd=str(ROOT))
        check("nfctl author-voice --build --json 退出 0",
              r.returncode == 0, r.stderr[-200:])
        try:
            obj = json.loads(r.stdout)
            check("CLI JSON 是声纹画像（active=true）",
                  obj.get("active") is True and "metrics" in obj)
        except Exception as exc:                              # noqa: BLE001
            check("CLI JSON 可解析", False, "%s: %s" % (exc, r.stdout[:200]))
        r2 = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "nfctl.py"),
             "--root", str(tmp), "author-voice", "--check", "--chapter", "2",
             "--json"],
            capture_output=True, text=True, encoding="utf-8",
            timeout=120, cwd=str(ROOT))
        check("nfctl author-voice --check --json 退出 0",
              r2.returncode == 0, r2.stderr[-200:])
        try:
            obj2 = json.loads(r2.stdout)
            check("CLI --check 返回逐维漂移",
                  obj2.get("ok") is True and isinstance(obj2.get("drift"), list))
        except Exception as exc:                              # noqa: BLE001
            check("CLI --check JSON 可解析", False,
                  "%s: %s" % (exc, r2.stdout[:200]))
    finally:
        os.chdir(origin)
        shutil.rmtree(tmp, ignore_errors=True)

    print()
    print("test_author_voice: %d passed, %d failed" % (len(PASS), len(FAIL)))
    raise SystemExit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
