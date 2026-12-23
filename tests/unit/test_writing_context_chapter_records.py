# -*- coding: utf-8 -*-
"""writing_context 接入章后记录（2026-12-23）：白名单 / 过滤 / 跳过 / 只读。

跑法：.venv/Scripts/python.exe tests/unit/test_writing_context_chapter_records.py
"""
import io
import json
import shutil
import sys
import tempfile
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from utils import chapter_records as CR                              # noqa: E402
from utils import writing_context as W                               # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                          ("  -> " + str(detail)[:260]) if (detail and not cond) else ""))


def write(root, rel, text):
    p = Path(root) / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


SETTING = {
    "characters": [
        {"id": "c001", "name": "甲", "role": "主角"},
        {"id": "c002", "name": "乙", "role": "配角"},
    ],
    "world": {
        "locations": [],
        "items": [{"id": "i001", "name": "钥匙"}],
        "factions": [{"id": "f001", "name": "灯枢堂"}],
        "magic_system": [], "rules": [],
    },
}


def make_ws():
    tmp = Path(tempfile.mkdtemp(prefix="nf_wc_crecords_"))
    write(tmp, "data/setting/setting.json", json.dumps(SETTING, ensure_ascii=False, indent=2))
    write(tmp, "data/chapters/raw/01.md", "第一章\n甲把钥匙拿走了。\n乙站在门口。\n")
    write(tmp, "data/chapters/raw/02.md", "第二章\n甲回到灯枢堂。\n乙跟在他后面。\n")
    return tmp


def snapshot_bytes(tmp):
    return (tmp / CR.RECORDS_REL).read_bytes()


def main():
    tmp = make_ws()
    try:
        ok, e1 = CR.save_event(tmp, chapter=1, title="甲拿走钥匙", content="甲把钥匙带走了。",
                               quote="甲把钥匙拿走了。", related_entities=["character:c001", "item:i001"],
                               confirmed=True)
        assert ok, e1
        ok, e2 = CR.save_event(tmp, chapter=1, title="乙在门外", content="乙在门口等。",
                               quote="乙站在门口。", related_entities=["character:c002"],
                               confirmed=True)
        assert ok, e2
        ok, _e2b = CR.save_event(tmp, chapter=1, title="乙看门", content="乙守着门口。",
                                 quote="乙站在门口。", related_entities=["character:c002"],
                                 confirmed=True)
        assert ok
        ok, e3 = CR.save_event(tmp, chapter=2, title="乙跟着回家", content="乙一路跟着甲。",
                               quote="乙跟在他后面。", related_entities=["character:c002"],
                               confirmed=True)
        assert ok, e3
        ok, _ = CR.save_report(tmp, chapter=1, summary="第一版小结", quote="甲把钥匙拿走了。",
                               issues=["旧问题"], related_entities=["character:c001"], confirmed=True)
        assert ok
        ok, r2 = CR.save_report(tmp, chapter=1, summary="第二版小结", quote="甲把钥匙拿走了。",
                                issues=["钥匙还没还"], related_entities=["character:c001"], confirmed=True)
        assert ok, r2
        ok, old_rep = CR.save_report(tmp, chapter=1, summary="作废的小结", quote="甲把钥匙拿走了。",
                                     confirmed=True)
        assert ok
        ok, _ = CR.void_record(tmp, record_id=old_rep["id"], reason="写错了", confirmed=True)
        assert ok
        ok, _ = CR.void_record(tmp, record_id=e2["id"], reason="记重了", confirmed=True)
        assert ok
        ok, _ = CR.save_state_change(tmp, chapter=1, kind="mental", subject_id="character:c001",
                                     quote="甲把钥匙拿走了。", from_value="平静", to_value="警觉",
                                     confirmed=True)
        assert ok
        ok, _ = CR.save_state_change(tmp, chapter=1, kind="relationship",
                                     subject_id="character:c001", object_id="character:c002",
                                     quote="甲把钥匙拿走了。", from_value="陌生", to_value="信任",
                                     confirmed=True)
        assert ok
        ok, _ = CR.save_state_change(tmp, chapter=1, kind="ownership", subject_id="item:i001",
                                     quote="甲把钥匙拿走了。", from_value="", to_value="character:c001",
                                     confirmed=True)
        assert ok
        ok, _ = CR.save_state_change(tmp, chapter=2, kind="mental", subject_id="character:c002",
                                     quote="乙跟在他后面。", from_value="怀疑", to_value="放心",
                                     confirmed=True)
        assert ok
        before = snapshot_bytes(tmp)

        res = W.build_context(tmp, chapter=3,
                              participants=["character:c001", "item:i001"])
        ctx = res["context"]
        cr_ctx = ctx.get("chapter_records") or {}
        block = res["block"]
        rows = res["manifest"]["fields"]
        notes = res["notes"]

        check("build_context 只读：章后记录文件字节不变", snapshot_bytes(tmp) == before)
        check("上一章记录总是带上（第 2 章乙的心理变化）",
              any(sc.get("chapter") == 2 and sc.get("subject") == "乙"
                  and sc.get("from") == "怀疑" and sc.get("to") == "放心"
                  for sc in cr_ctx.get("state_changes") or []), cr_ctx.get("state_changes"))
        evs = cr_ctx.get("events") or []
        check("与参与实体相关的事件进上下文（第 1 章甲拿走钥匙）",
              any(e.get("chapter") == 1 and e.get("title") == "甲拿走钥匙" for e in evs), evs)
        check("作废事件与不相关且非上一章的事件不进上下文",
              any(e.get("title") == "乙跟着回家" for e in evs)
              and all(e.get("title") not in ("乙在门外", "乙看门") for e in evs), evs)
        check("不相关且非上一章的事件文字不进 block",
              "乙守着门口" not in block and "乙在门口等" not in block)
        reps = cr_ctx.get("reports") or []
        check("章报告同一章只取最新版本",
              len(reps) == 1 and reps[0].get("summary") == "第二版小结"
              and reps[0].get("issues") == ["钥匙还没还"], reps)
        check("旧版与作废报告不进 block",
              "第一版小结" not in block and "作废的小结" not in block)
        changes = cr_ctx.get("state_changes") or []
        kinds = {sc.get("kind") for sc in changes}
        check("三类状态变化都在（含实体编号已换成名字）",
              {"人物心理状态", "人物关系状态", "物品归属"} <= kinds, changes)
        check("归属变化：空归属写成“无主”、新归属换成角色名",
              any(sc.get("kind") == "物品归属" and sc.get("from") == "无主"
                  and sc.get("to") == "甲" for sc in changes), changes)
        check("状态变化只带白名单字段（无内部编号/锚点）",
              all(set(sc) <= set(W.CHAPTER_RECORD_STATE_FIELDS) for sc in changes), changes)

        sections = {r["section"] for r in rows}
        check("manifest 记录三类章后记录字段",
              {"chapter_record.event", "chapter_record.report",
               "chapter_record.state_change"} <= sections, sorted(sections))
        bad = [r for r in rows if r["field"] not in (res["manifest"]["whitelist"].get(r["section"]) or [])]
        check("manifest 全部字段都在白名单里", not bad, bad[:3])
        check("章后记录带出块到 world 槽",
              "之前章节的章后记录" in W.render_parts(res)["world"]
              and "甲拿走钥匙" in block and "第二版小结" in block
              and "钥匙还没还" in block and "平静 → 警觉" in block, block[-400:])
        check("内部字段不进 block（实体编号/id/锚点/关联字段）",
              all(s not in block for s in (
                  "character:c001", "item:i001", "ev-", "rp-", "sc-",
                  "related_entities", "revision_id", "content_hash", "evidence")),
              block[-400:])
        check("作废记录有说明",
              any("已作废" in n for n in notes), notes)
        check("没有不可用记录时说明不带干扰 note",
              not any("读不出来" in n for n in notes), notes)

        # 待复核：正文改过 → 记录跳过并写 note
        tmp2 = make_ws()
        try:
            ok, _ = CR.save_event(tmp2, chapter=1, title="旧记录", content="旧内容",
                                  quote="甲把钥匙拿走了。", related_entities=["character:c001"],
                                  confirmed=True)
            assert ok
            write(tmp2, "data/chapters/raw/01.md", "第一章\n甲把钥匙还回去了。\n")
            res2 = W.build_context(tmp2, chapter=2, participants=["character:c001"])
            blk2 = res2["block"]
            check("待复核记录不进上下文", "旧记录" not in blk2 and "旧内容" not in blk2)
            check("待复核有说明", any("待复核" in n for n in res2["notes"]), res2["notes"])

            # 坏章后记录文件 → 降级成 note，不让 build_context 崩
            write(tmp2, CR.RECORDS_REL, "{不是 JSON")
            res3 = W.build_context(tmp2, chapter=2, participants=["character:c001"])
            check("坏章后记录文件不崩、写 note",
                  any("章后记录读不出来" in n for n in res3["notes"])
                  and (res3["context"].get("chapter_records") or {}) == {
                      "events": [], "reports": [], "state_changes": []}, res3["notes"])
        finally:
            shutil.rmtree(tmp2, ignore_errors=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n" + "=" * 64)
    print("结果：%d 通过 / %d 失败" % (len(PASS), len(FAIL)))
    for x in FAIL:
        print("  - " + x)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
