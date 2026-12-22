# -*- coding: utf-8 -*-
"""一次性迁移：给已有记录补证据锚点（2026-12-22，证据锚定卡 1）。

默认**只预演**（只读）；加 `--yes` 才写盘。

迁移对象：
1. `data/state/foreshadow_status.json` 里已有 `evidence` + 章号、还没有 `evidence_anchor` 的人工记录；
   找得到当前正文里的逐字引文才补；找不到的列出来、不动它（旧记录不删、不改）。
2. `data/state/story_state.json`：旧事件没有锚点 → 用 `story_state.rebuild()` 重扫一遍；
   旧事件/旧版本快照不会被改，只是按当前正文重建事件并写新版本快照。

回滚：
- 写前会把 `foreshadow_status.json`、`story_state.json` 与旧的 `evidence_revisions/`
  原样备份到 `data/state/history/evidence_anchor_<时间戳>/`；
- 恢复时把备份文件拷回原位，并删掉 `data/state/evidence_revisions/`（若迁移前不存在）。
- 本脚本不删任何原有数据。

用法：
    python scripts/migrate_evidence_anchors.py            # 预演
    python scripts/migrate_evidence_anchors.py --yes      # 执行
    python scripts/migrate_evidence_anchors.py --root <工作区>
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from datetime import datetime
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))


STATE_FILES = ("foreshadow_status.json", "story_state.json")


def _state_dir(root: Path) -> Path:
    return root / "data" / "state"


def _backup(root: Path, ts: str) -> Path:
    dest = _state_dir(root) / "history" / ("evidence_anchor_" + ts)
    dest.mkdir(parents=True, exist_ok=True)
    for name in STATE_FILES:
        src = _state_dir(root) / name
        if src.is_file():
            shutil.copy2(src, dest / name)
    rev = _state_dir(root) / "evidence_revisions"
    if rev.exists():
        shutil.copytree(rev, dest / "evidence_revisions", dirs_exist_ok=True)
    return dest


def plan_foreshadow(root: Path) -> dict:
    """只读**: 哪些伏笔证据能补锚点、哪些跳过。"""
    from utils import foreshadow as FS
    from utils import evidence_anchor as ea
    root = Path(root)
    sp = _state_dir(root) / "foreshadow_status.json"
    if not sp.is_file():
        return {"total": 0, "candidates": [], "skipped": [], "existing": 0}
    try:
        data = json.loads(sp.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"total": 0, "candidates": [], "skipped": ["foreshadow_status.json 读不出来"],
                "existing": 0}
    if not isinstance(data, dict):
        return {"total": 0, "candidates": [], "skipped": ["foreshadow_status.json 不是对象"],
                "existing": 0}
    try:
        items = {i["id"]: i for i in FS.collect(
            outline_dir=root / "data" / "outline" / "chapters",
            global_outline=root / "data" / "outline" / "global.md",
            status_path=sp)["items"]}
    except Exception:                                          # noqa: BLE001
        items = {}
    candidates, skipped, existing = [], [], 0
    for fid, entry in sorted(data.items()):
        if not isinstance(entry, dict):
            continue
        if entry.get("evidence_anchor"):
            existing += 1
            continue
        if entry.get("evidence_void"):
            continue
        quote = entry.get("evidence")
        if not isinstance(quote, str) or not quote.strip():
            continue
        pc = entry.get("plantedChapter")
        if pc in (None, ""):
            pc = (items.get(fid) or {}).get("planted")
        try:
            pc = int(pc)
        except (TypeError, ValueError):
            pc = None
        if pc is None:
            skipped.append("%s：没有埋点章号，无法锚定" % fid)
            continue
        cur = ea.current_chapter(root, pc)
        if cur is None:
            skipped.append("%s：第 %d 章正文不存在，跳过" % (fid, pc))
            continue
        if cur["text"].find(quote) < 0:
            skipped.append("%s：原句在当前第 %d 章正文里找不到，跳过" % (fid, pc))
            continue
        candidates.append({"id": fid, "chapter": pc, "quote": quote})
    return {"total": len(data), "candidates": candidates, "skipped": skipped,
            "existing": existing}


def apply_foreshadow(root: Path, plan: dict) -> int:
    """执行伏笔锚点补全（调用方已备份）。返回补上的条数。"""
    from utils import evidence_anchor as ea
    root = Path(root)
    if not plan.get("candidates"):
        return 0
    sp = _state_dir(root) / "foreshadow_status.json"
    data = json.loads(sp.read_text(encoding="utf-8"))
    done = 0
    for item in plan.get("candidates") or []:
        fid = item["id"]
        entry = data.get(fid)
        if not isinstance(entry, dict):
            continue
        try:
            anchor = ea.make_anchor(root, item["chapter"], item["quote"])
        except ea.EvidenceError:
            continue
        entry["evidence_anchor"] = anchor
        done += 1
    if done:
        from utils.file_io import write_text
        write_text(sp, json.dumps(data, ensure_ascii=False, indent=1))
    return done


def plan_story_state(root: Path) -> dict:
    from utils import story_state as S
    root = Path(root)
    p = root / S.STATE_REL
    if not p.is_file():
        return {"exists": False, "events": 0, "missing_anchor": 0}
    try:
        state = S.load_state(root)
    except Exception:                                          # noqa: BLE001
        state = {}
    events = state.get("events") or []
    missing = sum(1 for e in events if not isinstance(e, dict)
                  or not isinstance(e.get("anchor"), dict))
    return {"exists": True, "events": len(events), "missing_anchor": missing}


def apply_story_state(root: Path) -> dict:
    from utils import story_state as S
    state = S.rebuild(Path(root))
    return {"events": len(state.get("events") or [])}


def migrate(root=".", yes=False) -> dict:
    """预演/执行一次迁移，返回摘要 dict（不抛可预期错误）。"""
    root = Path(root).resolve()
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    fp = plan_foreshadow(root)
    sp = _plan_story_state(root)
    out = {"root": str(root), "ts": ts, "applied": bool(yes),
           "foreshadow": fp, "story_state": sp, "backup": "", "written": {}}
    if not yes:
        return out
    backup = _backup(root, ts)
    out["backup"] = str(backup)
    out["written"]["foreshadow"] = apply_foreshadow(root, fp)
    if sp.get("missing_anchor"):
        out["written"]["story_state"] = apply_story_state(root)
    else:
        out["written"]["story_state"] = "skip (no missing anchor)"
    return out


def _plan_story_state(root):
    return plan_story_state(root)


def _print_summary(res: dict) -> None:
    print("[migrate_evidence_anchors] root=%s" % res["root"])
    fp = res["foreshadow"]
    print("伏笔：共 %d 条，已锚定 %d，可补 %d，跳过 %d"
          % (fp.get("total", 0), fp.get("existing", 0),
             len(fp.get("candidates") or []), len(fp.get("skipped") or [])))
    for s in fp.get("skipped") or []:
        print("  - " + s)
    sp = res["story_state"]
    print("事实/时间线：story_state %s；事件 %d，缺锚点 %d"
          % ("存在" if sp.get("exists") else "不存在", sp.get("events", 0),
             sp.get("missing_anchor", 0)))
    if res.get("applied"):
        print("已写：%s" % json.dumps(res.get("written") or {}, ensure_ascii=False))
        print("回滚备份：%s（拷回 data/state 下；若迁移前没有 evidence_revisions 则删掉该目录）"
              % res.get("backup"))
    else:
        print("这是预演（只读）。确认后加 --yes 执行。")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="给已有伏笔/事实/时间线记录补证据锚点（默认只预演）")
    ap.add_argument("--root", default=str(Path(__file__).resolve().parents[1]),
                    help="项目根（默认仓库/工作区根）")
    ap.add_argument("--yes", action="store_true", help="真写盘（默认预演）")
    args = ap.parse_args(argv)
    res = migrate(args.root, yes=args.yes)
    _print_summary(res)
    return 0


if __name__ == "__main__":
    sys.exit(main())
