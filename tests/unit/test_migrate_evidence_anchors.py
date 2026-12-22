# -*- coding: utf-8 -*-
"""证据锚点迁移脚本回归（migrate_evidence_anchors，2026-12-22）。

钉住：
- 默认只预演：不写状态、不写 revision、不建 backup；
- 可补的补、找不到原文的列在 skipped 里、旧条目原样保留；
- 执行前有备份（原 foreshadow_status/story_state），执行后锚点落盘、story_state 重扫带锚点。

用法：python tests/unit/test_migrate_evidence_anchors.py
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

import migrate_evidence_anchors as M                    # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                          ("  -> " + str(detail)[:220]) if (detail and not cond) else ""))


def _fixture(tmp):
    for d in ("data/outline/chapters", "data/chapters/raw", "data/state", "data/setting"):
        (tmp / d).mkdir(parents=True, exist_ok=True)
    (tmp / "data/setting/setting.json").write_text(json.dumps({
        "characters": [{"name": "沈砚"}], "items": [{"name": "怀表"}],
    }, ensure_ascii=False), encoding="utf-8")
    (tmp / "data/outline/global.md").write_text(
        "## 伏笔清单\n- f001 | 起 | 埋：船头的灯 | 收：第 3 章 | 状态：未回收\n"
        "- f002 | 承 | 埋：旧钥匙 | 收：第 4 章 | 状态：未回收\n", encoding="utf-8")
    (tmp / "data/chapters/raw/01.md").write_text(
        "开头😀。船头的灯😀亮着。2018 年冬，沈砚掏出怀表。", encoding="utf-8")
    (tmp / "data/state/foreshadow_status.json").write_text(json.dumps({
        "f001": {"status": "open", "plantedChapter": 1, "evidence": "船头的灯😀亮着"},
        "f002": {"status": "open", "plantedChapter": 1, "evidence": "这句不在正文里"},
        "f003": {"status": "closed", "reason": "手工回收"},
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    (tmp / "data/state/story_state.json").write_text(json.dumps({
        "version": 1, "updated_at": None, "conflicts": [],
        "events": [{"chapter": 1, "type": "act", "who": "沈砚", "evidence": "旧事件"}],
    }, ensure_ascii=False), encoding="utf-8")


def main():
    tmp = Path(tempfile.mkdtemp(prefix="nf_migrate_anchor_"))
    try:
        _fixture(tmp)
        before_f = (tmp / "data/state/foreshadow_status.json").read_bytes()
        before_s = (tmp / "data/state/story_state.json").read_bytes()
        print("\n[1] 预演（只读）")
        res = M.migrate(tmp, yes=False)
        check("可补 1 条、跳过 1 条、已锚定 0",
              len(res["foreshadow"]["candidates"]) == 1
              and len(res["foreshadow"]["skipped"]) == 1
              and res["foreshadow"]["existing"] == 0, res["foreshadow"])
        check("story_state 旧事件缺锚点 1",
              res["story_state"].get("missing_anchor") == 1, res["story_state"])
        check("预演不写 foreshadow_status", (tmp / "data/state/foreshadow_status.json").read_bytes() == before_f)
        check("预演不写 story_state", (tmp / "data/state/story_state.json").read_bytes() == before_s)
        check("预演不建 evidence_revisions / 备份",
              not (tmp / "data/state/evidence_revisions").exists()
              and not (tmp / "data/state/history").exists())

        print("\n[2] 执行（带备份）")
        res2 = M.migrate(tmp, yes=True)
        check("执行报告 applied=True 且备份存在",
              res2.get("applied") is True and res2.get("backup")
              and Path(res2["backup"]).is_dir(), res2.get("backup"))
        b = Path(res2["backup"])
        check("备份里有旧 foreshadow_status / story_state",
              (b / "foreshadow_status.json").read_bytes() == before_f
              and (b / "story_state.json").read_bytes() == before_s,
              sorted(p.name for p in b.iterdir()))
        fs = json.loads((tmp / "data/state/foreshadow_status.json").read_text(encoding="utf-8"))
        check("f001 补上 evidence_anchor（六项齐）",
              isinstance(fs["f001"].get("evidence_anchor"), dict)
              and fs["f001"]["evidence_anchor"].get("start") == 4,
              fs["f001"])
        check("f002 找不到原文 -> 不补锚点但旧字段保留",
              "evidence_anchor" not in fs["f002"]
              and fs["f002"].get("evidence") == "这句不在正文里", fs["f002"])
        check("f003 不动", fs["f003"] == {"status": "closed", "reason": "手工回收"})
        st = json.loads((tmp / "data/state/story_state.json").read_text(encoding="utf-8"))
        events = st.get("events") or []
        check("story_state 重扫带锚点",
              events and all(isinstance(e.get("anchor"), dict) and
                             all(k in e["anchor"] for k in ("chapter_id", "version",
                                                            "revision_id", "start", "quote",
                                                            "content_hash"))
                             for e in events), events[:1])
        check("evidence_revisions 已建立",
              (tmp / "data/state/evidence_revisions/index.json").is_file())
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
