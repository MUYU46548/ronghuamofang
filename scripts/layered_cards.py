# -*- coding: utf-8 -*-
"""分层状态卡 CLI（2026-12-23，12-13 报告卡 5 的写入口）。

数据层在 `utils/layered_cards.py`（`data/state/layered_cards.json`）；本文件只是
作者写入口，不调模型、不生成内容、不碰正文/设定/章后记录。

用法（在项目根执行）：
    python scripts/layered_cards.py --list [--json]
    python scripts/layered_cards.py --planning --level volume --card-id v1 \\
        --premise "船队被困在灰闸口。" --yes
    python scripts/layered_cards.py --state --volume v1 --entity-id character:c001 \\
        --current-goal "查清旧钥匙的来历" --arc-progress 20 --yes
    python scripts/layered_cards.py --scope --chapter 2 --volume v1 \\
        --participants character:c001,location:loc1 --yes

`--list` 只读；`--planning` / `--state` / `--scope` 不带 `--yes` 只打印“将写什么”
（预演，不落盘），带 `--yes` 才算作者确认并写盘。未传的字段沿用旧值（数据层语义）。
"""
import argparse
import json
import sys
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

try:
    from utils.console import ensure_utf8_stdout
    ensure_utf8_stdout()
except Exception:                                              # noqa: BLE001
    pass

from utils import layered_cards as LC                        # noqa: E402


def _split_list(value):
    if value in (None, ""):
        return None
    out = []
    for piece in str(value).split(","):
        s = piece.strip()
        if s and s not in out:
            out.append(s)
    return out


def _names(root):
    try:
        from utils import entity_registry as er
        reg = er.valid_ids(root)
        return {eid: str(ent.get("name") or eid) for eid, ent in reg.items()}
    except Exception:                                          # noqa: BLE001
        return {}


def _print_planning(data):
    planning = data.get("planning") or {}
    for lv, label in (("volume", "卷"), ("part", "篇"), ("scene", "场景")):
        cards = planning.get(lv) or {}
        print("%s规划卡：%d 张" % (label, len(cards)))
        for cid, card in cards.items():
            if not isinstance(card, dict):
                continue
            parent = []
            if card.get("volume"):
                parent.append("卷 %s" % card["volume"])
            if card.get("part"):
                parent.append("篇 %s" % card["part"])
            print("  - %s%s" % (cid, ("（" + "，".join(parent) + "）") if parent else ""))
            for field, tag in (("premise", "前提"), ("major_conflict", "主要冲突"),
                               ("key_turning_points", "关键转折点"),
                               ("start_state", "开始状态"), ("end_state", "结束状态"),
                               ("continuity_notes", "连续性备注")):
                v = card.get(field)
                if not v:
                    continue
                if isinstance(v, (list, tuple)):
                    v = "；".join(str(x) for x in v)
                print("      %s：%s" % (tag, v))


def _print_states(data, names):
    vol_map = ((data.get("entity_states") or {}).get("volume") or {})
    total = sum(len(v) for v in vol_map.values() if isinstance(v, dict))
    print("分卷状态卡：%d 张" % total)
    for vol, cards in vol_map.items():
        if not isinstance(cards, dict):
            continue
        for eid, card in cards.items():
            if not isinstance(card, dict):
                continue
            disp = names.get(eid, eid)
            print("  - 卷 %s / %s（%s）" % (vol, disp, eid))
            for field, tag in (("participation_scope", "参与程度"),
                               ("current_goal", "当前目标"),
                               ("start_state", "开始状态"),
                               ("planned_end_state", "计划结束状态"),
                               ("arc_progress", "弧线进度"),
                               ("psychological_state", "心理状态"),
                               ("public_state", "公开状态"),
                               ("hidden_state", "隐藏状态")):
                v = card.get(field)
                if v in (None, ""):
                    continue
                if field == "arc_progress":
                    v = "%s%%" % v
                print("      %s：%s" % (tag, v))


def _print_scopes(data, names):
    scopes = data.get("chapter_scopes") or {}
    print("章段映射：%d 章" % len(scopes))
    keys = []
    for k in scopes:
        try:
            keys.append((int(k), k))
        except (TypeError, ValueError):
            keys.append((0, k))
    for _, key in sorted(keys):
        entry = scopes.get(key)
        if not isinstance(entry, dict):
            continue
        bits = []
        for field, tag in (("volume", "卷"), ("part", "篇"), ("scene", "场景")):
            if entry.get(field):
                bits.append("%s %s" % (tag, entry[field]))
        print("  - 第 %s 章：%s" % (key, "，".join(bits) or "（未定范围）"))
        parts = entry.get("participants") or []
        if parts:
            print("      参与实体：%s"
                  % "、".join("%s（%s）" % (names.get(p, p), p) for p in parts))


def _list(args):
    data = LC.load_cards(args.root)
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0
    print("分层状态卡：%s" % ("已创建" if data.get("exists") else "未创建（还没有任何卡）"))
    names = _names(args.root)
    _print_planning(data)
    _print_states(data, names)
    _print_scopes(data, names)
    return 0


def _preview(msg, payload):
    print("预演（未写盘）：" + msg)
    print("加 --yes 才写入 data/state/layered_cards.json。")
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


def _planning(args):
    if not args.level or not args.card_id:
        print("缺 --level 或 --card-id", file=sys.stderr)
        return 2
    payload = {
        "level": args.level, "card_id": args.card_id,
        "volume": args.volume, "part": args.part,
        "premise": args.premise, "major_conflict": args.major_conflict,
        "key_turning_points": args.turning_point,
        "start_state": args.start_state, "end_state": args.end_state,
        "continuity_notes": args.continuity_notes,
    }
    if not args.yes:
        return _preview("将保存 %s 规划卡 %s" % (args.level, args.card_id), payload)
    ok, res = LC.save_planning_card(
        args.root, args.level, args.card_id, volume=args.volume, part=args.part,
        premise=args.premise, major_conflict=args.major_conflict,
        key_turning_points=args.turning_point, start_state=args.start_state,
        end_state=args.end_state, continuity_notes=args.continuity_notes,
        confirmed=True)
    if not ok:
        print("保存失败：%s" % res, file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print("已保存 %s 规划卡 %s" % (args.level, args.card_id))
    return 0


def _state(args):
    if not args.volume or not args.entity_id:
        print("缺 --volume 或 --entity-id", file=sys.stderr)
        return 2
    payload = {
        "volume": args.volume, "entity_id": args.entity_id,
        "participation_scope": args.participation_scope,
        "current_goal": args.current_goal,
        "start_state": args.start_state,
        "planned_end_state": args.planned_end_state,
        "arc_progress": args.arc_progress,
        "psychological_state": args.psychological_state,
        "public_state": args.public_state,
        "hidden_state": args.hidden_state,
    }
    if not args.yes:
        return _preview("将保存卷 %s / %s 的分卷状态卡"
                        % (args.volume, args.entity_id), payload)
    ok, res = LC.save_entity_state_card(
        args.root, args.volume, args.entity_id,
        participation_scope=args.participation_scope,
        current_goal=args.current_goal, start_state=args.start_state,
        planned_end_state=args.planned_end_state,
        arc_progress=args.arc_progress,
        psychological_state=args.psychological_state,
        public_state=args.public_state, hidden_state=args.hidden_state,
        confirmed=True)
    if not ok:
        print("保存失败：%s" % res, file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print("已保存卷 %s / %s 的分卷状态卡" % (args.volume, args.entity_id))
    return 0


def _scope(args):
    if not args.chapter:
        print("缺 --chapter", file=sys.stderr)
        return 2
    parts = _split_list(args.participants)
    payload = {"chapter": args.chapter, "volume": args.volume, "part": args.part,
               "scene": args.scene, "participants": parts}
    if not args.yes:
        return _preview("将设置第 %s 章的当前段" % args.chapter, payload)
    ok, res = LC.set_chapter_scope(
        args.root, args.chapter, volume=args.volume, part=args.part,
        scene=args.scene, participants=parts, confirmed=True)
    if not ok:
        print("保存失败：%s" % res, file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print("已设置第 %s 章的当前段" % args.chapter)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="分层状态卡（规划卡 / 分卷状态卡 / 章段映射；零模型）")
    ap.add_argument("--root", default=".", help="项目根（默认当前目录）")
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--list", action="store_true", help="列出全部卡（只读）")
    mode.add_argument("--planning", action="store_true", help="保存卷/篇/场景规划卡")
    mode.add_argument("--state", action="store_true", help="保存角色/势力分卷状态卡")
    mode.add_argument("--scope", action="store_true", help="设置某章的当前段")
    ap.add_argument("--yes", action="store_true", help="确认写盘（作者动作）")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    # 规划卡
    ap.add_argument("--level", default=None, help="volume / part / scene")
    ap.add_argument("--card-id", default=None, help="规划卡编号")
    ap.add_argument("--premise", default=None)
    ap.add_argument("--major-conflict", default=None)
    ap.add_argument("--turning-point", action="append", default=None,
                    help="关键转折点（可重复，每条一个）")
    ap.add_argument("--end-state", default=None)
    ap.add_argument("--continuity-notes", default=None)
    # 分卷状态卡 / 章段映射
    ap.add_argument("--volume", default=None, help="卷编号（状态卡必填；篇/场景卡上级卷）")
    ap.add_argument("--part", default=None, help="篇编号（场景卡上级篇）")
    ap.add_argument("--scene", default=None, help="场景编号")
    ap.add_argument("--entity-id", default=None, help="实体编号（角色/势力）")
    ap.add_argument("--participation-scope", default=None)
    ap.add_argument("--current-goal", default=None)
    ap.add_argument("--planned-end-state", default=None)
    ap.add_argument("--arc-progress", type=int, default=None)
    ap.add_argument("--psychological-state", default=None)
    ap.add_argument("--public-state", default=None)
    ap.add_argument("--hidden-state", default=None)
    # 规划卡与状态卡共用
    ap.add_argument("--start-state", default=None)
    # 章段映射
    ap.add_argument("--chapter", type=int, default=None)
    ap.add_argument("--participants", default=None, help="参与实体编号，逗号分隔")
    args = ap.parse_args(argv)
    try:
        if args.list:
            return _list(args)
        if args.planning:
            return _planning(args)
        if args.state:
            return _state(args)
        return _scope(args)
    except LC.LayeredCardError as e:
        print("分层状态卡读不出来：%s" % e, file=sys.stderr)
        return 1
    except Exception as e:                                     # noqa: BLE001
        print("分层状态卡命令失败：%s: %s" % (type(e).__name__, e),
              file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
