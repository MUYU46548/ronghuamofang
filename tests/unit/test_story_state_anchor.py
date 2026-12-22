# -*- coding: utf-8 -*-
"""事实/时间线事件（story_state）的证据锚定回归（2026-12-22）。

钉住：
- 新扫出的事件带六项锚点（chapter/version/revision/start/quote/hash）；
- 引文按字符下标可逐字切片（含 emoji 的正文）；
- `annotate_review()` 只读：正文改了后返回副本带 `needs_review=True`，
  不改盘上旧事件、不改锚点。

用法：python tests/unit/test_story_state_anchor.py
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

from utils import story_state as S                               # noqa: E402
from utils import evidence_anchor as EA                          # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                          ("  -> " + str(detail)[:220]) if (detail and not cond) else ""))


def _fixture(tmp):
    (tmp / "data/setting").mkdir(parents=True)
    (tmp / "data/setting/setting.json").write_text(json.dumps({
        "characters": [{"name": "沈砚"}, {"name": "韩拙"}],
        "items": [{"name": "怀表"}],
    }, ensure_ascii=False), encoding="utf-8")
    raw = tmp / "data/chapters/raw"
    raw.mkdir(parents=True)
    t1 = "😀 开头。沈砚掏出怀表。"
    t2 = "2018 年冬，边城下雪。"
    (raw / "01.md").write_text(t1, encoding="utf-8")
    (raw / "02.md").write_text(t2, encoding="utf-8")
    return t1, t2


def main():
    tmp = Path(tempfile.mkdtemp(prefix="nf_state_anchor_"))
    try:
        t1, t2 = _fixture(tmp)
        print("\n[1] 新扫出的事件带证据锚点")
        state = S.rebuild(tmp)
        events = [e for e in state.get("events") or [] if isinstance(e.get("anchor"), dict)]
        check("事件带 anchor", len(events) >= 2, len(state.get("events") or []))
        check("六项锚点齐", all(all(k in e["anchor"] for k in EA.ANCHOR_FIELDS)
                            for e in events), [e.get("anchor") for e in events[:1]])
        check("version=1 / revision_id 有值",
              all(e["anchor"]["version"] == 1 and e["anchor"]["revision_id"]
                  for e in events), [e["anchor"] for e in events[:1]])

        ev1 = next((e for e in events if e.get("chapter") == 1), None)
        check("第 1 章有事件", bool(ev1))
        if ev1:
            a = ev1["anchor"]
            check("emoji 后面的 start 是字符下标",
                  a["start"] == t1.find(a["quote"]), (a.get("start"), t1.find(a["quote"])))
            check("按偏移逐字切片成立",
                  t1[a["start"]:a["start"] + len(a["quote"])] == a["quote"], a)
            check("quote 保留原句（非截断 evidence）",
                  isinstance(a["quote"], str) and len(a["quote"]) >= 2, a)
            check("content_hash = raw 正文 sha256",
                  a["content_hash"] == EA.sha256_text(t1), a)

        print("\n[2] annotate_review：正文没变 → 不标待复核")
        reviewed = S.annotate_review(tmp)
        check("当前正文未变时 needs_review=False",
              all(e.get("needs_review") is False
                  for e in reviewed.get("events") or [] if isinstance(e.get("anchor"), dict)),
              [e.get("anchor_status") for e in reviewed.get("events") or []][:3])

        print("\n[3] 正文改了 → 副本标 needs_review，盘上旧记录不动")
        before = (tmp / S.STATE_REL).read_bytes()
        changed = t1 + "改了一句😀。"
        (tmp / "data/chapters/raw/01.md").write_text(changed, encoding="utf-8")
        reviewed2 = S.annotate_review(tmp)
        old1 = next((e for e in reviewed2.get("events") or []
                     if isinstance(e.get("anchor"), dict) and e.get("chapter") == 1), None)
        check("第 1 章旧事件标 needs_review=True",
              bool(old1) and old1.get("needs_review") is True
              and old1.get("anchor_status") == "needs_review", old1)
        old2 = next((e for e in reviewed2.get("events") or []
                     if isinstance(e.get("anchor"), dict) and e.get("chapter") == 2), None)
        check("第 2 章未变事件仍为 False",
              bool(old2) and old2.get("needs_review") is False, old2)
        check("盘上 story_state 字节未变（只读）",
              (tmp / S.STATE_REL).read_bytes() == before)
        stored = S.load_state(tmp)
        stored_a = [e.get("anchor") for e in stored.get("events") or []
                    if isinstance(e.get("anchor"), dict) and e.get("chapter") == 1][0]
        check("旧锚点与引文原样保留",
              stored_a == ev1["anchor"], stored_a)

        print("\n[4] 改正文后重新扫 → 新版本 v2，不覆盖旧快照")
        state2, _mine = S.update_chapter(tmp, 1, changed)
        ev_new = [e for e in state2.get("events") or []
                  if isinstance(e.get("anchor"), dict) and e.get("chapter") == 1]
        check("新事件指向 version=2",
              ev_new and all(e["anchor"]["version"] == 2 for e in ev_new),
              [e["anchor"]["version"] for e in ev_new])
        check("旧版本快照仍在（可回查）",
              EA.read_revision(tmp, ev1["anchor"]["revision_id"]) == t1)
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
