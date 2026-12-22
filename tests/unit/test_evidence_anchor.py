# -*- coding: utf-8 -*-
"""证据锚定底座自检（evidence_anchor，2026-12-22）。

钉住：
- 引文按字符下标（一个 emoji 算 1 个字符；leading/trailing 空白与换行原样保留）；
- 版本不可变：同章同内容复用、不同内容版本号递增；
- 正文改后旧锚点 quote 仍对得上旧版本，但 `needs_review=True` 且不改锚点；
- 位置不对/引文找不到/空引文直接拒绝。

用法：python tests/unit/test_evidence_anchor.py
"""
import io
import json
import shutil
import sys
import tempfile
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from utils import evidence_anchor as ea                            # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                          ("  -> " + str(detail)[:220]) if (detail and not cond) else ""))


def main():
    tmp = Path(tempfile.mkdtemp(prefix="nf_evanchor_"))
    try:
        raw = tmp / "data" / "chapters" / "raw" / "01.md"
        raw.parent.mkdir(parents=True)
        text = "开头😀\n  引文带空格  \n乙说：“走吧。”"
        raw.write_text(text, encoding="utf-8")
        quote = "引文带空格"
        print("\n[1] 锚定带 emoji/空白/换行的正文")
        anchor = ea.make_anchor(tmp, 1, quote)
        start = text.find(quote)
        check("start 是字符下标（emoji 算 1）", anchor["start"] == start and start == 6,
              (anchor["start"], start))
        check("quote 原样保留", anchor["quote"] == quote)
        check("字段齐 six 项", set(ea.ANCHOR_FIELDS) <= set(anchor), anchor)
        check("version=1 / revision_id 有值",
              anchor["version"] == 1 and bool(anchor["revision_id"]), anchor)
        check("content_hash = 正文 sha256",
              anchor["content_hash"] == ea.sha256_text(text), anchor)
        check("按偏移切片逐字相等",
              text[anchor["start"]:anchor["start"] + len(anchor["quote"])] == quote)
        ok = ea.verify_anchor(anchor, tmp)
        check("刚锚定时 status=ok", ok["status"] == "ok" and not ok["needs_review"], ok)

        # 带前后空白的引文也能保留
        q2 = "\n  引文带空格  \n"
        a2 = ea.make_anchor(tmp, 1, q2)
        check("含换行/空白引文仍按原样定位",
              text[a2["start"]:a2["start"] + len(q2)] == q2, a2)

        print("\n[2] 版本不可变 / 同内容复用 / 新内容递增")
        a3 = ea.make_anchor(tmp, 1, quote)
        check("同章同内容复用同一 revision/version",
              a3["revision_id"] == anchor["revision_id"] and a3["version"] == 1, a3)
        old = anchor
        changed_text = text + "\n后面加了一段。"
        raw.write_text(changed_text, encoding="utf-8")
        a4 = ea.make_anchor(tmp, 1, "后面加了一段。")
        check("新内容 version 递增到 2",
              a4["version"] == 2 and a4["revision_id"] != old["revision_id"], a4)
        rc = ea.verify_anchor(old, tmp)
        check("旧记录在正文变化后标 needs_review",
              rc["status"] == "needs_review" and rc["needs_review"] is True, rc)
        check("旧锚点本身不被改动",
              old["quote"] == quote and old["start"] == start
              and old["content_hash"] == ea.sha256_text(text))
        check("旧版本快照仍可读回",
              ea.read_revision(tmp, old["revision_id"]) == text)
        check("新旧 revision 都在索引里",
              len(json.loads((tmp / ea.INDEX_REL).read_text(encoding="utf-8"))
                  .get("revisions", [])) == 2)

        print("\n[3] 拒绝路径")
        try:
            ea.make_anchor(tmp, 1, "根本不存在的句子")
            bad = False
        except ea.EvidenceError:
            bad = True
        check("找不到引文 -> 拒", bad)
        try:
            ea.make_anchor(tmp, 1, quote, start=start + 1)
            bad2 = False
        except ea.EvidenceError:
            bad2 = True
        check("位置不对 -> 拒", bad2)
        try:
            ea.make_anchor(tmp, 1, "")
            bad3 = False
        except ea.EvidenceError:
            bad3 = True
        check("空引文 -> 拒", bad3)
        bad_anchor = dict(anchor, quote="被改过的引文")
        check("锚点被改坏 -> invalid",
              ea.verify_anchor(bad_anchor, tmp)["status"] == "invalid")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n" + "=" * 60)
    print("  通过 %d / 失败 %d" % (len(PASS), len(FAIL)))
    for f in FAIL:
        print("    -", f)
    print("=" * 60)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
