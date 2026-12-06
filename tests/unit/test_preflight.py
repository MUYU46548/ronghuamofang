# -*- coding: utf-8 -*-
"""空书预检自检（`utils.preflight` + `nfctl preflight`，不调模型）。

守六件事：

1. 空工作区逐项点名，且**每一项都带“去哪补”**（只报“未完成”不算判据）；
2. 必须补的项（书名/章数/单章字数区间/素材）没齐 → `ok=False`、退出码 1；
3. 补齐一项后重跑，**那一项转绿**，其余照旧红；
4. 书名还是“示例书名（待填写）”一律不通过 —— 占位符不能冒充书名；
5. `chapter.target_words` 写成 dict → 明说“必须是列表”（这个坑会让消费方全线炸）；
6. 世界规则表为空 → 说“这一层没生效”，**不报 0 命中冒充通过**。

专名纪律：夹具全部自造，不碰真实素材的专名。
用法：python tests/unit/test_preflight.py
"""
import io
import json
import subprocess
import sys
import tempfile
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))

from utils.preflight import collect, render_report  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  → " + str(detail)[:240]) if detail else ""))


def w(root, rel, text):
    p = Path(root) / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


def items(data):
    return {it["id"]: it for it in data["items"]}


def fill_required(root, name="雾港记", genre="悬疑", chapters=3, tw="[4000, 5000]"):
    w(root, "config/project.yaml",
      'book:\n  name: "%s"\n  genre: "%s"\n  chapters: %d\n  target_words: 15000\n'
      % (name, genre, chapters))
    w(root, "config/system.yaml", "chapter:\n  target_words: %s\n" % tw)
    w(root, "materials/raw/角色卡.md",
      "# 角色：黎野\n\n## 基本信息\n\n- 身份：巡夜人\n- 简介：码头上认路的人\n")


def main():
    # ---------- 1. 空工作区：逐项点名 + 每项有去处 ----------
    print("== 1. 空工作区逐项点名 ==")
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        data = collect(root)
        it = items(data)
        print("    blocking=%s" % data["blocking"])
        check("空工作区判不能开工（ok=False）", data["ok"] is False)
        for iid in ("book_name", "book_chapters", "target_words", "materials"):
            check("%s 是必须补的" % iid, it[iid]["required"] and it[iid]["status"] != "ok",
                  it[iid])
        check("必须补的 4 项全进 blocking",
              set(data["blocking"]) == {"book_name", "book_chapters",
                                        "target_words", "materials"}, data["blocking"])
        missing = [x for x in data["items"] if x["status"] != "ok"]
        check("每一项缺的都有 fix（不是只报“未完成”）",
              all(x["fix"].strip() for x in missing),
              [x["id"] for x in missing if not x["fix"].strip()])
        text = render_report(data)
        check("报告里出现“去哪补”", "去哪补" in text)
        check("报告里出现“开不了工”", "开不了工" in text)

    # ---------- 2. 补齐一项 → 那一项转绿 ----------
    print("== 2. 补一项后重跑，那一项转绿 ==")
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        before = items(collect(root))
        # 只补素材这一项（书名/章数/区间照旧空着）
        w(root, "materials/raw/角色卡.md",
          "# 角色：黎野\n\n## 基本信息\n\n- 身份：巡夜人\n")
        after = items(collect(root))
        print("    materials: %s → %s" % (before["materials"]["status"],
                                          after["materials"]["status"]))
        check("补了素材 → materials 转绿", after["materials"]["status"] == "ok")
        check("只补素材时书名仍未填（其余照旧红）",
              after["book_name"]["status"] != "ok")
        check("只补素材时整体仍不能开工", collect(root)["ok"] is False)
        fill_required(root)
        check("全部补齐后才 ok", collect(root)["ok"] is True)

    # ---------- 3. 占位符书名不算填了 ----------
    print("== 3. 占位符书名 ==")
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        fill_required(root, name="示例书名（待填写）")
        d = items(collect(root))
        check("占位符书名判 missing", d["book_name"]["status"] == "missing",
              d["book_name"]["detail"])
        check("占位符书名进了 blocking", "book_name" in collect(root)["blocking"])

    # ---------- 4. target_words 写成 dict ----------
    print("== 4. 单章字数区间写成 dict ==")
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        fill_required(root)
        w(root, "config/system.yaml",
          "chapter:\n  target_words:\n    low: 4000\n    high: 7200\n")
        d = items(collect(root))
        check("dict 形态判 missing", d["target_words"]["status"] == "missing")
        check("明说必须是列表", "列表" in d["target_words"]["detail"],
              d["target_words"]["detail"])

    # ---------- 5. 世界规则表为空 ----------
    print("== 5. 世界规则表为空 ==")
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        fill_required(root)
        d = items(collect(root))
        check("没规则时状态不是 ok", d["world_rules"]["status"] != "ok")
        check("明说“这一层没生效”", "没生效" in d["world_rules"]["detail"],
              d["world_rules"]["detail"])
        w(root, "config/world_rules.yaml",
          "rules:\n  - name: 配给制\n    statement: 货币已废除\n"
          "    forbidden: [外包, 工资]\n    severity: error\n")
        d2 = items(collect(root))
        check("写了规则后转绿", d2["world_rules"]["status"] == "ok",
              d2["world_rules"]["detail"])

    # ---------- 6. CLI：JSON + 退出码 ----------
    print("== 6. CLI 退出码与 JSON ==")
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        c1 = subprocess.run([sys.executable, str(REPO / "scripts" / "nfctl.py"),
                             "--root", str(root), "preflight", "--json"],
                            capture_output=True, text=True, encoding="utf-8")
        print("    空工作区 rc=%s" % c1.returncode)
        check("空工作区 → 退出码 1", c1.returncode == 1, c1.returncode)
        try:
            payload = json.loads(c1.stdout)
            ok_json = payload["ok"] is False and payload["blocking"]
        except Exception as e:                              # noqa: BLE001
            payload, ok_json = {}, False
            print("    JSON 解析失败：%s / stdout=%s" % (e, c1.stdout[:200]))
        check("--json 给机读结果（ok/blocking）", bool(ok_json), str(payload)[:160])

        fill_required(root)
        c2 = subprocess.run([sys.executable, str(REPO / "scripts" / "nfctl.py"),
                             "--root", str(root), "preflight", "--json"],
                            capture_output=True, text=True, encoding="utf-8")
        print("    补齐后 rc=%s" % c2.returncode)
        check("必须项齐了 → 退出码 0", c2.returncode == 0, c2.returncode)

    print("\n%d 通过 / %d 失败" % (len(PASS), len(FAIL)))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
