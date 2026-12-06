# -*- coding: utf-8 -*-
"""考据问答自检（`utils.canon_qa` + `nfctl ask`，不调模型）。

用户 2026-12-06 的原话：

> “我现在在绒花墨坊问‘灯枢堂的专属移动战舰叫什么？是什么时候首次被提及的？
> 原作中有没有记载过交付日期？’，它大概会炸，而且在小说里都是乱写的，会和既往设定冲突。”

本用例守五件事：

1. **书上写得有** → 名字/日期/首见章都能指到具体章 + 行 + 原句；
2. **书上只提到、没写名字** → 明说“提到过但没写名字”，不许编一个名字；
3. **书上根本没写这件事**（交付日期）→ 明说“没记载”，并且不拿“交付”出现在别处来冒充；
4. **全书没有这个对象** → `not_found` + 相近名字只作为线索，并写明不许替换；
5. **正文有、设定集没有的专名** → 明确提示“还没进正典”（这正是“乱写会和设定冲突”的入口）。

专名纪律：夹具全部自造，不碰真实素材的专名。
用法：python tests/unit/test_canon_qa.py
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

from utils.canon_qa import GROUNDED, NO_EVIDENCE, NOT_FOUND, PARTIAL, ask, render  # noqa: E402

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


SETTING = {
    "characters": [
        {"name": "岑渡", "role": "引航员", "traits": ["寡言"], "snippet": "认得每一道暗礁"},
    ],
    "world": {"locations": [{"name": "灰闸口", "description": "退潮才露出来的旧闸"}],
              "factions": [{"name": "灯枢堂", "description": "以船运起家的旧商号"}],
              "items": [], "magic_system": []},
    "plot_fragments": [],
    "timeline": [],
}


def base_root():
    root = Path(tempfile.mkdtemp(prefix="nf_canonqa_"))
    w(root, "config/project.yaml", 'book:\n  name: "闸口旧事"\n  chapters: 4\n')
    w(root, "data/setting/setting.json", json.dumps(SETTING, ensure_ascii=False, indent=2))
    return root


def main():
    # ---------- 1. 书上写得有名字和日期 ----------
    print("== 1. 原文写了名字与日期 ==")
    root = base_root()
    w(root, "data/chapters/refined/01.md",
      "第一章\n\n灯枢堂的船队靠上灰闸口，岑渡在船头记水位。\n")
    w(root, "data/chapters/refined/02.md",
      "第二章\n\n灯枢堂那艘专属移动战舰泊在闸外，舰身漆成灰白。\n")
    w(root, "data/chapters/refined/03.md",
      "第三章\n\n灯枢堂的“灰隼”号战舰首次下水，交付日期定在秋分。\n")
    d = ask("灯枢堂的专属移动战舰叫什么？是什么时候首次被提及的？原作中有没有记载过交付日期？",
            root=root)
    print("    verdict=%s subject=%s mentions=%s" % (d["verdict"], d["subject"], d["mention_count"]))
    check("认出了对象 灯枢堂", d["subject"] == "灯枢堂", d["subject"])
    check("总判定为有记载", d["verdict"] in (GROUNDED, PARTIAL), d["verdict"])
    kinds = {f["type"]: f for f in d["findings"]}
    print("    子问题：", [(k, v["status"]) for k, v in kinds.items()])
    check("“叫什么”答出了原文里的名字",
          kinds.get("name", {}).get("status") == GROUNDED and "灰隼" in kinds["name"]["answer"],
          kinds.get("name"))
    check("“什么时候首次被提及”指到第 2 章（不是第 1 章——第 1 章没提战舰）",
          "第 2 章" in kinds.get("date", {}).get("answer", ""), kinds.get("date", {}).get("answer"))
    check("“有没有记载交付日期”答有，并给出原句",
          kinds.get("exist", {}).get("status") == GROUNDED
          and any("交付日期" in e["quote"] for e in kinds["exist"]["evidence"]),
          kinds.get("exist"))
    check("首次提及是最早那一处（章号+行号）",
          d["first_mention"] and d["first_mention"]["chapter"] == 1, d["first_mention"])
    text = render(d)
    check("人读报告带“出处”与原句", "出处" in text and "原句" in text)

    # ---------- 2. 只提到过、没写名字 ----------
    print("== 2. 提到过但没写名字 ==")
    root2 = base_root()
    w(root2, "data/chapters/refined/01.md",
      "第一章\n\n灯枢堂的船队靠岸。\n")
    w(root2, "data/chapters/refined/02.md",
      "第二章\n\n灯枢堂那艘专属移动战舰泊在闸外，舰身漆成灰白。\n")
    d2 = ask("灯枢堂的专属移动战舰叫什么？", root=root2)
    f2 = d2["findings"][0]
    print("    status=%s answer=%s" % (f2["status"], f2["answer"][:60]))
    check("“叫什么”不编名字：判为没写",
          f2["status"] == NO_EVIDENCE and "没写" in f2["answer"], f2["answer"])
    check("同时如实说“提到过”（给了原句）", bool(f2["evidence"]), f2["evidence"][:1])
    check("提醒写名字要在设定集登记", "设定集" in (f2.get("note") or ""), f2.get("note"))

    # ---------- 3. 书上没写交付日期 ----------
    print("== 3. 书上没有交付日期 ==")
    root3 = base_root()
    w(root3, "data/chapters/refined/02.md",
      "第二章\n\n灯枢堂那艘专属移动战舰泊在闸外。\n")
    w(root3, "data/chapters/refined/04.md",
      "第四章\n\n码头工头抱怨过别的货船交付太慢。\n")   # “交付”出现，但不是这艘舰
    d3 = ask("灯枢堂的专属移动战舰有没有记载过交付日期？", root=root3)
    f3 = d3["findings"][0]
    print("    status=%s answer=%s note=%s" % (f3["status"], f3["answer"][:50],
                                               (f3.get("note") or "")[:50]))
    check("判为没记载", f3["status"] == NO_EVIDENCE, f3["status"])
    check("明说“没有和它同句出现过”", "同句" in f3["answer"], f3["answer"])
    check("别处的“交付”只当提示（不当答案）",
          "第 4 章" in (f3.get("note") or "") and not f3["evidence"], f3.get("note"))

    # ---------- 4. 全书没有这个对象 ----------
    print("== 4. 全书没有这个对象 ==")
    root4 = base_root()
    w(root4, "data/chapters/refined/01.md", "第一章\n\n灯枢堂的船队靠岸。\n")
    d4 = ask("苍梧号的舰长是谁？", root=root4)
    print("    verdict=%s subject=%s" % (d4["verdict"], d4["subject"]))
    check("判为全书没有", d4["verdict"] == NOT_FOUND, d4["verdict"])
    check("结论里点名对象", "苍梧号" in d4["headline"], d4["headline"])
    check("相近名字带“只是线索”的口径",
          all("线索" in s["why"] for s in d4["suggestions"]) if d4["suggestions"] else True)
    check("口径里写明不许拿相近名字代替", "不要用相近名字" in d4["rule"], d4["rule"])

    # ---------- 5. 正文有、设定集没有的专名 ----------
    print("== 5. 正文有、设定集没有 ==")
    root5 = base_root()
    w(root5, "data/chapters/refined/01.md",
      "第一章\n\n白鹭号停在外港，灯枢堂的人在卸货。\n")
    d5 = ask("白鹭号", root=root5)
    print("    subject=%s notes=%s" % (d5["subject"], d5["notes"]))
    check("把这个专名认出来了（正文里出现）", d5["subject"] == "白鹭号", d5["subject"])
    check("提示它没进正典（没在设定集里）",
          any("没进正典" in n or "没有条目" in n for n in d5["notes"]), d5["notes"])

    # ---------- 6. 没有正文时不许装成通过 ----------
    print("== 6. 没有正文 ==")
    root6 = base_root()
    d6 = ask("灯枢堂的移动战舰叫什么？", root=root6)
    print("    verdict=%s headline=%s" % (d6["verdict"], d6["headline"]))
    check("无正文时明说没东西可查", "没有正文" in " ".join(d6["notes"]) or "没东西可查" in d6["headline"],
          d6["notes"])
    check("无正文时不给“有记载”", d6["verdict"] in (NO_EVIDENCE, NOT_FOUND), d6["verdict"])

    # ---------- 7. CLI ----------
    print("== 7. CLI ==")
    root7 = base_root()
    w(root7, "data/chapters/refined/03.md",
      "第三章\n\n灯枢堂的“灰隼”号战舰首次下水。\n")
    c = subprocess.run([sys.executable, str(REPO / "scripts" / "nfctl.py"),
                        "--root", str(root7), "ask", "灯枢堂的战舰叫什么？", "--json"],
                       capture_output=True, text=True, encoding="utf-8")
    print("    rc=%s" % c.returncode)
    check("CLI 退出码 0（有据可查）", c.returncode == 0, c.returncode)
    try:
        payload = json.loads(c.stdout)
        ok_json = payload.get("subject") == "灯枢堂" and payload.get("findings")
    except Exception as e:                                  # noqa: BLE001
        payload, ok_json = {}, False
        print("    JSON 解析失败：%s / %s" % (e, c.stdout[:200]))
    check("--json 给机读结果", bool(ok_json), str(payload)[:160])

    c2 = subprocess.run([sys.executable, str(REPO / "scripts" / "nfctl.py"),
                         "--root", str(root7), "ask", "苍梧号的舰长是谁？", "--json"],
                        capture_output=True, text=True, encoding="utf-8")
    check("查不到时退出码 1（能当判据）", c2.returncode == 1, c2.returncode)

    # ---------- 8. 正文专名对账 ----------
    print("== 8. 正文专名对账 ==")
    from utils.canon_qa import entity_drift, render_entity_drift
    root8 = base_root()
    w(root8, "data/chapters/refined/01.md",
      "第一章\n\n灯枢堂的船队靠上灰闸口，岑渡在船头记水位。\n")
    w(root8, "data/chapters/refined/02.md",
      "第二章\n\n“灰隼”号战舰泊在闸外，白鹭号跟在后面。\n")
    d8 = entity_drift(root=root8)
    names8 = {it["name"] for it in d8["found"]}
    print("    verdict=%s found=%s" % (d8["verdict"], sorted(names8)))
    check("已登记的名字不报（灯枢堂/岑渡/灰闸口）",
          not ({"灯枢堂", "岑渡", "灰闸口"} & names8), sorted(names8))
    check("正文里冒出来的新名字要报（灰隼号/白鹭号）",
          {"灰隼号", "白鹭号"} <= names8, sorted(names8))
    check("每条都带首见的章/行/原句",
          all(it["first"]["chapter"] and it["first"]["line"] and it["first"]["quote"]
              for it in d8["found"]))
    check("判为 unregistered（能当闸）", d8["verdict"] == "unregistered", d8["verdict"])
    check("报告里给出处置口径（补设定或改名）", "补进设定集" in render_entity_drift(d8))

    # ---------- 8b. 空工作区：不许说“全书没有这个对象” ----------
    # 2026-12-06 作者实测打回：空工作区里问“某某和某某什么关系”，界面答
    # “全书没有这个对象” —— 读起来像“这本书没写”，实际是“这里根本没有这本书”。
    print("== 8b. 空工作区（没有正文也没有设定集）==")
    import tempfile as _tf
    with _tf.TemporaryDirectory() as _td:
        bare = Path(_td)
        d = ask("某某和某某是什么关系？", root=bare)
        print("    verdict=%s headline=%s" % (d["verdict"], d["headline"][:60]))
        check("判为 no_book（不是 not_found）", d["verdict"] == "no_book", d["verdict"])
        check("话里点明“没有任何来源”（不是“书上没写”）",
              "没有正文" in d["headline"] and "素材" in d["headline"], d["headline"])
        check("带回工作区与 has_text/has_setting（界面要显示在查哪本书）",
              d.get("root") and d.get("has_text") is False
              and d.get("has_setting") is False, (d.get("root"), d.get("has_text")))
        check("no_book 时不编“书里没写”", "书里" not in d["headline"], d["headline"])

    # ---------- 8c. 没有正文、只有素材卡：照样能查 ----------
    # 作者 2026-12-06：“没有书难道问不了吗？工作区没有书才是开工常态。”
    print("== 8c. 只有素材卡（没有正文/设定集）==")
    root9 = Path(tempfile.mkdtemp(prefix="nf_canonqa_mat_"))
    w(root9, "config/project.yaml", 'book:\n  name: "闸口旧事"\n  chapters: 4\n')
    w(root9, "materials/raw/势力灯枢堂.md",
      "# 势力：灯枢堂\n\n## 基本信息\n\n- 简介：以船运起家的旧商号\n- 专属：一艘移动战舰，叫灰隼号\n")
    d9 = ask("灯枢堂的移动战舰叫什么？", root=root9)
    print("    verdict=%s src=%s" % (d9["verdict"], d9["sources"]))
    check("没有正文也能给出答案（来自素材卡）", d9["verdict"] in (GROUNDED, PARTIAL),
          (d9["verdict"], d9["headline"]))
    ev = [e for f in d9["findings"] for e in (f["evidence"] or [])]
    check("证据标了出处是“素材”", any(e.get("kind") == "素材" for e in ev),
          [(e.get("kind"), e.get("label")) for e in ev][:3])
    check("素材卡里的名字被答出来（灰隼号）",
          any("灰隼号" in str(f.get("answer") or "") for f in d9["findings"]),
          [f.get("answer") for f in d9["findings"]])
    check("sources 里报出素材卡数量", d9["sources"].get("materials", 0) >= 1, d9["sources"])

    # ---------- 9. HTTP 端点（不经进程，直接调域模块） ----------
    print("== 9. HTTP 域模块 ==")
    import nf_api as api_mod
    from nf_api_domains import canon_qa as dom_cq

    class _H:
        def __init__(self, q):
            self._q = q

        def _query(self):
            return self._q

    old_root = api_mod.ROOT
    try:
        api_mod.ROOT = root8
        rc, payload = dom_cq.handle_canon_ask(_H({"q": ["灯枢堂的船队第一次出现在哪一章？"]}))
        check("/canon/ask 返回 200 且认出了对象",
              rc == 200 and payload.get("subject") == "灯枢堂", (rc, str(payload)[:120]))
        rc2, payload2 = dom_cq.handle_canon_entities(_H({}))
        check("/canon/entities 返回 200 且列出未登记名",
              rc2 == 200 and any(it["name"] == "白鹭号" for it in payload2.get("found") or []),
              (rc2, str(payload2)[:120]))
        rc3, payload3 = dom_cq.handle_canon_ask(_H({}))
        check("缺 q 时 400（不是 500）", rc3 == 400 and payload3.get("ok") is False, rc3)
    finally:
        api_mod.ROOT = old_root

    print("\n%d 通过 / %d 失败" % (len(PASS), len(FAIL)))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
