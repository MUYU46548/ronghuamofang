# -*- coding: utf-8 -*-
"""伏笔原句的证据锚定回归（2026-12-22）。

锁定四件事：
1. 记原句 = 把引文钉到当前章某一版（chapter/version/revision/start/quote/hash 六项齐）；
2. 已锚定不可改（再记同一/另一句都拒），引文/锚点不会被覆盖；
3. 正文改了 → 旧记录仍留原值，只多出 `needs_review`（不改记录内容）；
4. 作废必须写原因，且作废只写 `evidence_void`，不动原引文/锚点。

用法：python tests/unit/test_foreshadow_anchor.py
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

from utils import foreshadow as FS                                 # noqa: E402
from utils import evidence_anchor as EA                            # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                          ("  -> " + str(detail)[:220]) if (detail and not cond) else ""))


def _fixture(tmp):
    for d in ("data/outline/chapters", "data/chapters/raw", "data/state"):
        (tmp / d).mkdir(parents=True, exist_ok=True)
    (tmp / "data/outline/global.md").write_text(
        "# 整体大纲\n\n## 伏笔清单\n"
        "- f001 | 起 | 埋：船头的灯 | 收：第 3 章 | 状态：未回收\n"
        "- f002 | 承 | 埋：旧钥匙 | 收：第 4 章 | 状态：未回收\n",
        encoding="utf-8")
    (tmp / "data/outline/chapters/01.md").write_text(
        "## 第1章\n\n- 悬念钩子：船头的灯\n", encoding="utf-8")
    text = "开头😀。船头的灯五年只灭过两次。后面还有一句。\n"
    (tmp / "data/chapters/raw/01.md").write_text(text, encoding="utf-8")
    (tmp / "data/state/foreshadow_status.json").write_text("{}", encoding="utf-8")
    kw = dict(outline_dir=tmp / "data/outline/chapters",
              global_outline=tmp / "data/outline/global.md",
              status_path=tmp / "data/state/foreshadow_status.json",
              stale_after=30, latest_chapter=1)
    return text, kw


def main():
    tmp = Path(tempfile.mkdtemp(prefix="nf_fs_anchor_"))
    try:
        text, kw = _fixture(tmp)
        quote = "船头的灯五年只灭过两次"
        print("\n[1] 记原句 = 锚定")
        ok, msg = FS.set_evidence("f001", quote, 1, **kw)
        check("记原句成功", ok, msg)
        raw = json.loads((tmp / "data/state/foreshadow_status.json").read_text(encoding="utf-8"))
        entry = raw.get("f001") or {}
        anchor = entry.get("evidence_anchor") or {}
        check("六项锚点齐", all(k in anchor for k in EA.ANCHOR_FIELDS), anchor)
        check("chapter_id=ch01 / version=1 / 有 revision_id",
              anchor.get("chapter_id") == "ch01" and anchor.get("version") == 1
              and bool(anchor.get("revision_id")), anchor)
        check("start 是字符下标（emoji 算 1）",
              anchor.get("start") == text.find(quote) and text[anchor["start"]:
                                                           anchor["start"] + len(quote)] == quote,
              (anchor.get("start"), text.find(quote)))
        check("record 同时保留 evidence 字段", entry.get("evidence") == quote, entry)
        items = {i["id"]: i for i in FS.collect(**kw)["items"]}
        check("collect 透传锚点且刚锚定时 needs_review=False",
              items["f001"].get("evidence_anchor") == anchor
              and items["f001"].get("needs_review") is False, items.get("f001"))

        print("\n[2] 已锚定不可改")
        ok2, msg2 = FS.set_evidence("f001", "船头的灯五年只灭过两次。", 1, **kw)
        check("已锚定再记原句被拒", (not ok2) and "不可修改" in (msg2 or ""), msg2)
        raw2 = json.loads((tmp / "data/state/foreshadow_status.json").read_text(encoding="utf-8"))
        check("锚点与引文原样保留（没被覆盖）",
              (raw2["f001"].get("evidence_anchor") == anchor)
              and raw2["f001"].get("evidence") == quote, raw2["f001"])

        print("\n[3] 正文改了 → 记录不改，只标待复核")
        status_before = (tmp / "data/state/foreshadow_status.json").read_bytes()
        changed = text + "新增😀的一句。\n"
        (tmp / "data/chapters/raw/01.md").write_text(changed, encoding="utf-8")
        items2 = {i["id"]: i for i in FS.collect(**kw)["items"]}
        item2 = items2["f001"]
        check("正文变化后 needs_review=True",
              item2.get("needs_review") is True
              and (item2.get("evidence_review") or {}).get("status") == "needs_review",
              item2.get("evidence_review"))
        check("旧记录（引文+锚点）原文未动",
              item2.get("evidence") == quote
              and item2.get("evidence_anchor") == anchor, item2)
        check("collect 不写状态文件（字节不变）",
              (tmp / "data/state/foreshadow_status.json").read_bytes() == status_before)
        ok3, msg3 = FS.set_evidence("f001", "船头的灯五年只灭过两次", 1, **kw)
        check("正文变了也不能改旧记录", (not ok3), msg3)

        print("\n[4] 作废：必须写原因，且不动原记录")
        ok0, msg0 = FS.void_evidence("f001", "  ", **kw)
        check("空原因拒", (not ok0) and "原因" in (msg0 or ""), msg0)
        ok1, msg1 = FS.void_evidence("f001", "原句记错章了", **kw)
        check("写原因可作废", ok1, msg1)
        raw3 = json.loads((tmp / "data/state/foreshadow_status.json").read_text(encoding="utf-8"))
        e3 = raw3["f001"]
        check("作废不改原引文/锚点",
              e3.get("evidence") == quote and e3.get("evidence_anchor") == anchor, e3)
        check("作废原因落盘", (e3.get("evidence_void") or {}).get("reason") == "原句记错章了", e3)
        items3 = {i["id"]: i for i in FS.collect(**kw)["items"]}
        check("作废后不再算 needs_review",
              items3["f001"].get("needs_review") is False
              and (items3["f001"].get("evidence_review") or {}).get("status") == "voided",
              items3.get("f001"))

        print("\n[5] 新内容建新版本：v2（同章版本号递增）")
        ok4, msg4 = FS.set_evidence("f002", "新增😀的一句", 1, **kw)
        check("新伏笔在新正文上记原句成功", ok4, msg4)
        raw4 = json.loads((tmp / "data/state/foreshadow_status.json").read_text(encoding="utf-8"))
        a4 = raw4["f002"]["evidence_anchor"]
        check("新锚点 version=2 且指向新 revision",
              a4["version"] == 2 and a4["revision_id"] != anchor["revision_id"]
              and a4["content_hash"] == EA.sha256_text(changed), a4)
        check("新锚点按新正文偏移可切片",
              changed[a4["start"]:a4["start"] + len(a4["quote"])] == a4["quote"], a4)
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
