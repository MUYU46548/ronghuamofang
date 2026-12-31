# -*- coding: utf-8 -*-
"""§5.9 下一本书验收参照线（2026-12-31，问卷 1231 N2=A 全采纳）。

覆盖：
  1. 夹具工作区：17 项可通过，1 项（过程轮次）待人工归类；读数与 §5.9 表一致；
  2. 未配置/无数据时显式“未测”，绝不冒充通过（未生效不是通过）；
  3. 整轮回退能被识别（历史稿 v1→v2→v1 近似）；
  4. 最后一周 ≥3000 字大改能被识别；
  5. `nfctl acceptance --json` 可机读、退出码 0（全部已测且通过）。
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
                           "  → " + str(detail)[:300] if detail else ""))


def _write(path, text, mtime=None):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    if mtime is not None:
        os.utime(p, (mtime, mtime))


FINAL = """林三把灯搁在旧码头边的石桩上，风从堤外卷进来，灯穗贴在木柱上不动。船影在雾里慢慢靠岸，缆绳砸在石板上发出一声闷响。

“今天的潮比昨天高一寸，缆绳要再收半圈，不然船头会磕到旧石桩的。”顾循弯腰系好缆绳，把手心里的水甩净。远处航标的红灯闪了两下，码头上的秤杆跟着轻轻晃。

“你确定这船是昨夜走的吗？”顾循又问了一句，声音压得低。林三点了点头，伸手把油布掀开一角。

“灯还亮着，船就还没走远。”林三把油布往旁边一推，露出里面的旧木箱。箱角被水泡的发皱，墨线却还认得清。

旧木箱里并排摆着两卷湿透的图纸，纸角卷着，像是有人临行前匆忙折过一遍。潮水退下去以后，木桩与缆绳轻碰的声音格外清楚。

两人把图纸摊平在灯下，谁也没有先开口。码头的雾慢慢散了，远处传来一声低沉的汽笛。"""

RAW = FINAL.replace("船影在雾里慢慢靠岸，缆绳砸在石板上发出一声闷响。",
                    "船影在雾里靠岸，缆绳落在石板上响了一声。")
MID = RAW.replace("旧木箱里并排摆着两卷湿透的图纸，纸角卷着，像是有人临行前匆忙折过一遍。",
                  "旧木箱里并排放着两卷湿透的图纸，纸角卷着，像有人临行前匆忙折过。")


def _character(name):
    return {"name": name, "role": "船工"}


def _card(n):
    return {
        "chapter": n,
        "time_anchor": "2025-11",
        "location": "旧码头",
        "present": ["林三", "顾循"],
        "knowledge": {},
        "props": {"林三": ["灯"]},
        "key_values": [],
        "goals": ["找到木箱里的图纸"],
        "locked_quotes": ["潮水退下去以后，木桩与缆绳轻碰的声音格外清楚。"],
    }


def make_root():
    tmp = Path(tempfile.mkdtemp(prefix="nf_acc_"))
    _write(tmp / "config" / "project.yaml",
           "book:\n  name: 测试书\n  chapters: 2\n  target_words: [200, 400]\n")
    _write(tmp / "config" / "system.yaml", "engine: dsh\n")
    _write(tmp / "data" / "setting" / "setting.json",
           json.dumps({"characters": [_character("林三"), _character("顾循")],
                       "world": {"locations": [], "factions": []}}, ensure_ascii=False))
    for n in (1, 2):
        _write(tmp / "data" / "outline" / "chapters" / ("%02d.md" % n),
               "## 第%d章 旧码头\n- 目标字数：288\n" % n)
        _write(tmp / "data" / "chapters" / "raw" / ("%02d.md" % n), RAW)
        _write(tmp / "data" / "chapters" / "refined" / ("%02d.md" % n), FINAL)
        now = 1_800_000_000.0
        _write(tmp / "data" / "chapters" / "history" / ("ch%02d_v1.md" % n), RAW, now)
        _write(tmp / "data" / "chapters" / "history" / ("ch%02d_v2.md" % n), MID, now + 60)
        _write(tmp / "data" / "chapters" / "history" / ("ch%02d_v3.md" % n), FINAL, now + 120)
        _write(tmp / "data" / "canon" / "cards" / ("%02d.json" % n),
               json.dumps(_card(n), ensure_ascii=False))
    _write(tmp / "data" / "canon" / "facts.json",
           json.dumps({"version": 1, "facts": [], "cognition": []}))
    _write(tmp / "data" / "canon" / "anchors.json", json.dumps({
        "anchors": [{"text": "潮水退下去以后", "kind": "must_exist", "scope": "book"}],
    }, ensure_ascii=False))
    _write(tmp / "data" / "state" / "export_receipt.json", json.dumps({
        "book": "测试书", "gate": {"ok": True, "errors": [], "warnings": []},
    }, ensure_ascii=False))
    return tmp


def _rows(data):
    return {r["id"]: r for r in data["rows"]}


def main():
    from utils import acceptance_line as AL

    tmp = make_root()
    try:
        data = AL.collect(tmp)
        rows = _rows(data)
        print("[1] 干净夹具：§5.9 读数与状态")
        check("18 行齐全", len(data["rows"]) == len(AL.TARGETS),
              len(data["rows"]))
        check("ok 且只有 1 项待人工", data["ok"] is True
              and data["counts"]["pass"] == 17 and data["counts"]["manual"] == 1
              and data["counts"]["fail"] == 0 and data["counts"]["unmeasured"] == 0,
              data["counts"])
        check("逐字保留 ≥40%%（实测 %.3f）" % (rows["sentence_retention"]["measured"] or 0),
              rows["sentence_retention"]["status"] == "pass"
              and rows["sentence_retention"]["measured"] >= 0.4)
        check("新写句 ≤40%", rows["new_sentence_ratio"]["status"] == "pass")
        check("单章偏离细纲 ≤15%%（实测 %s）" % rows["outline_deviation"]["measured"],
              rows["outline_deviation"]["status"] == "pass"
              and rows["outline_deviation"]["measured"] == 0.0)
        check("最后一周大改 0 次", rows["late_week_big_edit"]["status"] == "pass"
              and rows["late_week_big_edit"]["measured"] == 0)
        check("时间锚覆盖 100%", rows["time_anchor_coverage"]["status"] == "pass"
              and rows["time_anchor_coverage"]["measured"] == 1.0)
        check("事实冲突 0", rows["fact_conflicts"]["status"] == "pass")
        check("作者原句误改 0", rows["author_quote_misedit"]["status"] == "pass")
        check("已修项回归 0", rows["regression"]["status"] == "pass")
        check("导出硬闸一次通过", rows["export_gate"]["status"] == "pass")
        check("整轮回退 0", rows["auto_rollback"]["status"] == "pass"
              and rows["auto_rollback"]["measured"] == 0)
        check("编辑量比 ≤0.6", rows["edit_volume"]["status"] == "pass"
              and 0 < rows["edit_volume"]["measured"] <= 0.6,
              rows["edit_volume"]["measured"])
        check("过程轮次=4（manual）", rows["process_rounds"]["status"] == "manual"
              and rows["process_rounds"]["measured"] == 4)
        check("对白字符占比 15–20%", rows["dialogue_char_share"]["status"] == "pass"
              and 0.15 <= rows["dialogue_char_share"]["measured"] <= 0.20,
              rows["dialogue_char_share"]["measured"])
        check("含对白段 ≥40%", rows["dialogue_para_share"]["status"] == "pass")
        check("单句成段 ≤20%", rows["single_sentence_para"]["status"] == "pass")
        for id_ in ("template_ranhou", "template_not_but", "template_dialogue_tag"):
            check("%s ≤ 目标" % id_, rows[id_]["status"] == "pass", rows[id_]["measured"])
        rendered = AL.render_text(data)
        check("文本输出含 Hyper 记号与 manual 说明",
              "✓" in rendered and "?" in rendered and "待人工归类" in rendered)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("[2] 空根：缺数据写未测，不冒充通过")
    empty = Path(tempfile.mkdtemp(prefix="nf_acc_empty_"))
    try:
        data = AL.collect(empty)
        rows = _rows(data)
        check("空根必为不通过（ok=False）", data["ok"] is False)
        check("未测不是 0 或通过",
              data["counts"]["pass"] == 0 and data["counts"]["fail"] == 0
              and data["counts"]["unmeasured"] >= 17, data["counts"])
        check("事实台账未生效明确写“不是通过”",
              rows["fact_conflicts"]["status"] == "unmeasured"
              and "不是通过" in rows["fact_conflicts"]["detail"])
        check("锚未生效也是未测", rows["regression"]["status"] == "unmeasured")
        check("空根时过程轮次仍 0（manual）",
              rows["process_rounds"]["status"] == "manual"
              and rows["process_rounds"]["measured"] == 0)
        check("文本输出包含“未测”", "未测" in AL.render_text(data))
    finally:
        shutil.rmtree(empty, ignore_errors=True)

    print("[3] 整轮回退能被识别")
    tmp = make_root()
    try:
        n = 1
        now = 1_800_000_000.0
        # v1 与 v3 近似相同，v2 是中间那一轮改动 → v3 算整轮回退
        _write(tmp / "data" / "chapters" / "history" / "ch01_v1.md", FINAL, now)
        _write(tmp / "data" / "chapters" / "history" / "ch01_v2.md", MID, now + 60)
        _write(tmp / "data" / "chapters" / "history" / "ch01_v3.md", FINAL, now + 120)
        data = AL.collect(tmp)
        rows = _rows(data)
        check("auto_rollback 报 1 轮", rows["auto_rollback"]["status"] == "fail"
              and rows["auto_rollback"]["measured"] == 1, rows["auto_rollback"]["evidence"])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("[4] 最后一周 ≥3000 字大改能被识别")
    tmp = make_root()
    try:
        big = RAW + "\n\n" + "新的旧城码头的石阶上，潮水退走以后留着一排湿漉漉的脚印。" * 120
        # 只有第 2 章最后一周有一轮追加了 3000+ 字；最新历史稿时间就是“这一周”的基准
        now = 1_800_000_000.0
        _write(tmp / "data" / "chapters" / "history" / "ch02_v1.md", RAW, now - 20 * 86400)
        _write(tmp / "data" / "chapters" / "history" / "ch02_v2.md", big, now - 3 * 86400)
        _write(tmp / "data" / "chapters" / "history" / "ch02_v3.md", big, now)
        data = AL.collect(tmp)
        rows = _rows(data)
        check("late_week_big_edit 报 ≥1 次",
              rows["late_week_big_edit"]["status"] == "fail"
              and rows["late_week_big_edit"]["measured"] >= 1,
              rows["late_week_big_edit"]["measured"])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("[5] CLI：nfctl acceptance --json 可机读、退出码 0")
    tmp = make_root()
    try:
        p = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "nfctl.py"), "acceptance",
             "--root", str(tmp), "--json"],
            capture_output=True, text=True, encoding="utf-8", timeout=120)
        check("exit 0", p.returncode == 0, (p.stderr or "")[-200:])
        try:
            payload = json.loads(p.stdout)
        except Exception:
            payload = None
        check("stdout 是 JSON 且 ok=True", bool(payload) and payload.get("ok") is True)
        check("JSON 含全部 rows", bool(payload) and len(payload.get("rows") or []) == len(AL.TARGETS))
        # 文本模式也跑一次，确保渲染不抛
        p2 = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "nfctl.py"), "acceptance",
             "--root", str(tmp)],
            capture_output=True, text=True, encoding="utf-8", timeout=120)
        check("文本模式 exit 0 且含抬头",
              p2.returncode == 0 and "下一本书的验收参照线" in p2.stdout,
              (p2.stderr or "")[-160:])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n" + "-" * 60)
    print("  PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    print("-" * 60)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
