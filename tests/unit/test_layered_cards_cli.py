# -*- coding: utf-8 -*-
"""分层状态卡 CLI（2026-12-23，第十一批）：作者写入口自检。

判什么：
1. `--list` 只读；没有卡文件时返回“未创建”，不写盘；
2. 写命令不带 `--yes` 只预演（打印将写什么），绝不写盘；
3. 带 `--yes` 才按数据层规则写（卷→篇→场景层级、只认已有实体编号、
   状态卡只收角色/势力、arc_progress 0–100、参与实体逗号列表）；
4. 写失败退出码非 0、stderr 说清原因，已有文件不被覆盖坏；
5. `--json` 输出可解析。

用法：python tests/unit/test_layered_cards_cli.py
"""
import io
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from utils import layered_cards as LC                            # noqa: E402

CLI = ROOT / "scripts" / "layered_cards.py"
PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  -> " + str(detail)[:240]) if (detail and not cond) else ""))


def build_workspace():
    tmp = Path(tempfile.mkdtemp(prefix="nf_lcards_cli_"))
    (tmp / "data" / "setting").mkdir(parents=True)
    (tmp / "data" / "setting" / "setting.json").write_text(json.dumps({
        "characters": [
            {"id": "c001", "name": "苏芷", "role": "药剂师"},
            {"id": "c002", "name": "周砚清", "role": "巡夜人"},
        ],
        "world": {"locations": [{"id": "loc1", "name": "灰闸口"}],
                  "factions": [{"id": "f001", "name": "灯枢堂"}],
                  "items": [], "magic_system": [], "rules": []},
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    return tmp


def run(tmp, args):
    cp = subprocess.run(
        [sys.executable, str(CLI), "--root", str(tmp)] + list(args),
        capture_output=True, text=True, encoding="utf-8", errors="replace")
    return cp.returncode, cp.stdout or "", cp.stderr or ""


def main():
    tmp = build_workspace()
    card_file = tmp / "data" / "state" / "layered_cards.json"
    try:
        print("\n[L1] --list 只读；没有卡文件时不写盘")
        rc, out, err = run(tmp, ["--list", "--json"])
        data = json.loads(out) if rc == 0 else {}
        check("空工作区 --list --json 退出 0", rc == 0, err)
        check("exists=false 且不创建文件", data.get("exists") is False and not card_file.exists())
        rc, out, err = run(tmp, ["--list"])
        check("空工作区 --list 文案说未创建", rc == 0 and "未创建" in out, out[:120])
        check("--list 之后仍没有写文件", not card_file.exists())

        print("\n[L2] 写命令不带 --yes：只预演，不写盘")
        rc, out, err = run(tmp, ["--planning", "--level", "volume", "--card-id", "v1",
                                 "--premise", "船队被困灰闸口。"])
        check("规划卡预演退出 0 并说未写盘", rc == 0 and "预演" in out and "未写盘" in out, out[:160])
        rc2, out2, err2 = run(tmp, ["--state", "--volume", "v1", "--entity-id",
                                    "character:c001", "--current-goal", "查钥匙"])
        check("状态卡预演不写盘", rc2 == 0 and "预演" in out2)
        rc3, out3, err3 = run(tmp, ["--scope", "--chapter", "2", "--volume", "v1",
                                    "--participants", "character:c001"])
        check("章段映射预演不写盘", rc3 == 0 and "预演" in out3)
        check("三次预演之后卡文件仍不存在", not card_file.exists())

        print("\n[L3] 带 --yes 才真正写；卷→篇→场景层级")
        rc, out, err = run(tmp, ["--planning", "--level", "volume", "--card-id", "v1",
                                 "--premise", "船队被困灰闸口。",
                                 "--major-conflict", "缺粮。",
                                 "--turning-point", "发现旧钥匙", "--turning-point", "雾散",
                                 "--start-state", "停摆。", "--end-state", "找到出口。",
                                 "--yes"])
        check("卷卡带 --yes 写入成功", rc == 0 and "已保存" in out, err)
        cards = LC.load_cards(tmp)
        v1 = ((cards.get("planning") or {}).get("volume") or {}).get("v1") or {}
        check("卷卡字段落盘（前提/冲突/转折点）",
              v1.get("premise") == "船队被困灰闸口。" and v1.get("major_conflict") == "缺粮。"
              and v1.get("key_turning_points") == ["发现旧钥匙", "雾散"], v1)
        rc, out, err = run(tmp, ["--planning", "--level", "part", "--card-id", "p1",
                                 "--yes"])
        check("篇卡没有所属卷 → 退出 1 并说明", rc == 1 and "所属卷" in err, (rc, err))
        rc, out, err = run(tmp, ["--planning", "--level", "part", "--card-id", "p1",
                                 "--volume", "v1", "--continuity-notes", "篇连续性",
                                 "--yes"])
        check("篇卡带 --volume 写入成功", rc == 0, err)
        rc, out, err = run(tmp, ["--planning", "--level", "scene", "--card-id", "s1",
                                 "--volume", "v1", "--yes"])
        check("场景卡没有所属篇 → 退出 1 并说明", rc == 1 and "所属篇" in err, (rc, err))
        rc, out, err = run(tmp, ["--planning", "--level", "scene", "--card-id", "s1",
                                 "--volume", "v1", "--part", "p1",
                                 "--continuity-notes", "场景连续性", "--yes"])
        check("场景卡带卷+篇写入成功", rc == 0, err)
        rc, out, err = run(tmp, ["--planning", "--level", "part", "--card-id", "p2",
                                 "--volume", "no-such-vol", "--yes"])
        check("篇卡挂在不存在的卷 → 退出 1", rc == 1 and "没有这张卷卡" in err, (rc, err))
        rc, out, err = run(tmp, ["--planning", "--level", "volume", "--card-id", "v2",
                                 "--premise", "第二卷", "--yes", "--json"])
        check("规划卡写成功时 --json 输出是合法 JSON",
              rc == 0 and json.loads(out).get("id") == "v2", out[:120])

        print("\n[L4] 分卷状态卡：只收角色/势力、编号校验、0–100")
        rc, out, err = run(tmp, ["--state", "--volume", "v1", "--entity-id",
                                 "character:c001", "--participation-scope", "主角",
                                 "--current-goal", "查清旧钥匙来历",
                                 "--start-state", "普通药剂师",
                                 "--planned-end-state", "知道自己是谁",
                                 "--arc-progress", "20", "--psychological-state", "警觉",
                                 "--public-state", "普通药剂师", "--hidden-state", "暗记",
                                 "--yes"])
        check("角色状态卡写入成功", rc == 0 and "已保存" in out, err)
        st = (((LC.load_cards(tmp).get("entity_states") or {}).get("volume") or {})
              .get("v1") or {}).get("character:c001") or {}
        check("状态卡字段落盘（目标/进度/隐藏状态）",
              st.get("current_goal") == "查清旧钥匙来历"
              and st.get("arc_progress") == 20 and st.get("hidden_state") == "暗记", st)
        rc, out, err = run(tmp, ["--state", "--volume", "v1", "--entity-id",
                                 "location:loc1", "--yes"])
        check("地点不能建状态卡 → 退出 1", rc == 1 and "角色或势力" in err, (rc, err))
        rc, out, err = run(tmp, ["--planning", "--level", "volume", "--card-id", "v1",
                                 "--premise", "不许改", "--yes"])
        check("已有卷卡可更新（未传字段沿用）", rc == 0)
        before = card_file.read_bytes()
        rc, out, err = run(tmp, ["--state", "--volume", "v1", "--entity-id",
                                 "character:c001", "--arc-progress", "120", "--yes"])
        check("arc_progress 越界 → 退出 1、说清 0–100", rc == 1 and "0–100" in err, (rc, err))
        check("越界失败没有改坏已有文件", card_file.read_bytes() == before)
        rc, out, err = run(tmp, ["--state", "--volume", "v1", "--entity-id",
                                 "苏芷", "--yes"])
        check("状态卡填裸名字 → 退出 1", rc == 1 and "不是已有实体编号" in err, (rc, err))

        print("\n[L5] 章段映射：参与实体编号列表")
        rc, out, err = run(tmp, ["--scope", "--chapter", "2", "--volume", "v1",
                                 "--part", "p1", "--scene", "s1",
                                 "--participants", "character:c001,location:loc1",
                                 "--yes"])
        check("章段映射写入成功", rc == 0 and "已设置" in out, err)
        sc = (LC.load_cards(tmp).get("chapter_scopes") or {}).get("2") or {}
        check("章段映射字段落盘（卷/篇/场景 + 参与实体）",
              sc.get("volume") == "v1" and sc.get("part") == "p1"
              and sc.get("scene") == "s1"
              and sc.get("participants") == ["character:c001", "location:loc1"], sc)
        rc, out, err = run(tmp, ["--scope", "--chapter", "3", "--volume", "v1",
                                 "--participants", "苏芷", "--yes"])
        check("参与实体填裸名字 → 退出 1", rc == 1 and "不是已有实体编号" in err, (rc, err))
        rc, out, err = run(tmp, ["--scope", "--chapter", "3", "--volume", "v1",
                                 "--participants", "character:c002", "--yes"])
        check("第二章之后仍可单独设章段", rc == 0)
        check("章段映射数量正确（2 章）",
              len(LC.load_cards(tmp).get("chapter_scopes") or {}) == 2)

        print("\n[L6] --list 列出清单；参数错误退出 2")
        rc, out, err = run(tmp, ["--list"])
        check("--list 列出卷规划卡（2 张）", rc == 0 and "卷规划卡：2 张" in out, out[:160])
        check("--list 列出分卷状态卡", "分卷状态卡" in out and "character:c001" in out)
        check("--list 列出章段映射（2 章）", "章段映射：2 章" in out)
        rc, out, err = run(tmp, ["--planning", "--level", "volume", "--card-id", "v9"])
        check("不带 --yes 的写命令仍只预演", rc == 0 and "预演" in out
              and "v9" not in (LC.load_cards(tmp).get("planning", {}).get("volume") or {}))
        rc, out, err = run(tmp, ["--planning", "--level", "volume", "--yes"])
        check("缺 --card-id → 退出 2", rc == 2 and "缺 --level 或 --card-id" in err, (rc, err))
        rc, out, err = run(tmp, [])
        check("没有模式参数 → argparse 退出 2", rc == 2)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n" + "=" * 62)
    print("通过 %d / 失败 %d" % (len(PASS), len(FAIL)))
    for f in FAIL:
        print("  FAIL:", f)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
