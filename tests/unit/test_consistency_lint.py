# -*- coding: utf-8 -*-
"""一致性检查（Python 增量规则）自检。

覆盖：
- 原型单测搬过来的边界：编辑距离、同章重复句、指纹不含行号、基线新增/已解决/未变；
- 墨坊形状的数据：refined>checked>raw、设定集 + alias.json 别名归并；
- 角色断线 / 从未同章的门槛（10 章、8 章、5 章、10 章）；
- 名字变体五道闸（开口说话 / 不是两个活跃说话人 / 频次 / 跨章 / 最小次数）；
- 伏笔记录：planted 章存在、evidence 原文回验、无 evidence 如实跳过、空 planted 不误报；
- foreshadow.collect 透传 evidence/plantedChapter，set_status 不抹掉锚点；
- 对比起点：save/load/diff，行号平移不算新问题。

用法：.venv\\Scripts\\python.exe tests\\unit\\test_consistency_lint.py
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

from utils import consistency_lint as C                              # noqa: E402
from utils import foreshadow as FS                                   # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                          ("  <- " + str(detail)[:240]) if (detail and not cond) else ""))


def write(root, rel, text):
    p = Path(root) / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


def mk_chapter(no, lines):
    return {"no": no, "file": "%02d.md" % no, "layer": "raw",
            "lines": list(lines), "text": "\n".join(lines),
            "title": "第%d章" % no}


def case_basics():
    print("\n[1] 基础函数")
    check("levenshtein：同一字为 0", C.levenshtein("顾北", "顾北") == 0)
    check("levenshtein：一字之差为 1", C.levenshtein("顾北", "顾白") == 1)
    check("levenshtein：多一字为 1", C.levenshtein("顾北", "顾北儿") == 1)
    check("levenshtein：两字为 2", C.levenshtein("顾北", "沈砚") == 2)
    check("is_plausible_name：人名像人名", C.is_plausible_name("顾北") is True)
    check("is_plausible_name：常用词被挡（喜欢）", C.is_plausible_name("喜欢") is False)
    check("is_plausible_name：尾字是动作词被挡（顾北站）", C.is_plausible_name("顾北站") is False)


def case_repeat():
    print("\n[2] 同章重复句")
    sent = "窗外的雨落了一夜，院墙上的青苔全被打湿了。"
    same = C.detect_repeated_sentences([mk_chapter(1, [sent, "中间夹一行。", sent])])
    check("同章重复要报", len(same) == 1, same)
    check("级别是 warn", same and same[0]["severity"] == "warn")
    check("带文件/行/原句", same and same[0]["file"] == "01.md" and same[0]["line"] == 1 and same[0]["snippet"])
    cross = C.detect_repeated_sentences([
        mk_chapter(1, [sent]), mk_chapter(2, [sent]),
    ])
    check("跨章重复不报（修辞呼应）", cross == [])
    short = C.detect_repeated_sentences([mk_chapter(1, ["好的。", "好的。"])])
    check("短句不算", short == [])
    no_punct = C.detect_repeated_sentences([mk_chapter(1, [
        "#新作#资料收藏#某个很长的标签行内容", "#新作#资料收藏#某个很长的标签行内容"])])
    check("无句末标点不算", no_punct == [])


def case_name_drift():
    print("\n[3] 名字变体（五道闸）")
    chapters = [
        mk_chapter(1, ["顾北推开门。", "顾白说：“我不去。”", "顾北在门口站了很久。"]),
        mk_chapter(2, ["顾北回头看了一眼。", "顾白在院中站了很久。", "顾北说：“走。”", "顾白说：“等等。”"]),
    ]
    known = {"顾北": "顾北"}
    findings = C.detect_name_drift(chapters, known)
    hit = [f for f in findings if f["rule"] == "name-drift" and "顾白" in f["title"]]
    check("开口说过话的形近候选要报（顾白→顾北）", len(hit) == 1, findings)
    check("typo 级为 error，并带原句/行号",
          hit and hit[0]["severity"] == "error" and hit[0]["line"] == 2 and "顾白" in hit[0]["snippet"],
          hit[:1])

    quiet = [
        mk_chapter(1, ["顾白推开门。", "顾北点头。"]),
        mk_chapter(2, ["顾白转身。", "顾白站住。", "顾北说：“走。”"]),
    ]
    q = [f for f in C.detect_name_drift(quiet, known) if "顾白" in f["title"]]
    check("没开口说过话的候选不报", q == [], q)

    single = [mk_chapter(1, ["顾白说：“我不去。”", "顾白回头。", "顾白发愣。"])]
    s = [f for f in C.detect_name_drift(single, known) if "顾白" in f["title"]]
    check("只在单章扎堆的候选不报（跨章闸）", s == [], s)

    active = [
        mk_chapter(1, ["顾白说：“一。”", "顾北说：“二。”"]),
        mk_chapter(2, ["顾白说：“三。”", "顾北说：“四。”"]),
        mk_chapter(3, ["顾白说：“五。”", "顾北说：“六。”"]),
    ]
    a = [f for f in C.detect_name_drift(active, known) if "顾白" in f["title"]]
    check("两个都是≥3 次的活跃说话人 → 不判笔误", a == [], a)

    seen = C.build_known_names(["顾北"], {"顾北": ["小顾"]})
    check("别名进已知名索引", "小顾" in seen and seen["小顾"] == "顾北")
    check("候选恰是别名时不报", all("小顾" not in f["title"] for f in C.detect_name_drift(
        [mk_chapter(1, ["小顾说：“走。”", "小顾回头。"]),
         mk_chapter(2, ["小顾说：“等等。”", "小顾站住。"])], seen)))


def case_matrix_and_dropout():
    print("\n[4] 出场矩阵 / 别名归并 / 断线 / 从未同章")
    chapters = [mk_chapter(i, ["沈砚点头。" if (i % 2 == 1 and i <= 19) else
                               ("程砧点头。" if i <= 20 else "没有人开口。"),
                               "顾北看着。" if i <= 10 else "没有人说话。"])
                for i in range(1, 22)]
    # 第 1 章用别名：小顾 → 顾北
    chapters[0]["lines"].append("小顾笑了一下。")
    chapters[0]["text"] = "\n".join(chapters[0]["lines"])
    _cols, rows = C.build_matrix_rows(chapters, ["沈砚", "程砧", "顾北", "许眠"],
                                      {"顾北": ["小顾"]})
    by = {r["name"]: r for r in rows}
    check("矩阵共 4 行", len(rows) == 4, [r["name"] for r in rows])
    check("别名归并到正主：顾北第 1 章 2 次", by["顾北"]["per_chapter"].get("1") == 2,
          by["顾北"]["per_chapter"])
    check("沈砚 span=10 / 程砧 span=10", by["沈砚"]["span"] == 10 and by["程砧"]["span"] == 10)
    check("许眠零出场仍是 0", by["许眠"]["total"] == 0 and by["许眠"]["span"] == 0)
    check("矩阵列数 = 章节数 21", len(by["顾北"]["cells"]) == 21)
    fs = C.detect_dropouts(rows, chapters)
    drop = [f for f in fs if "顾北" in f["title"]]
    check("出现过 8 章、之后缺 11 章 → 报角色断线", len(drop) == 1, fs)
    check("断线标题/级别/章号", drop and drop[0]["severity"] == "info"
          and "第 10 章之后再未出现" in drop[0]["title"])
    check("沈砚/程砧最后章仍出现 → 不报断线",
          not any("沈砚" in f["title"] or "程砧" in f["title"] for f in fs), fs)
    pairs = C.detect_never_met(rows)
    check("沈砚/程砧从未同章被点名", ["沈砚", "程砧"] in pairs, pairs)
    check("与顾北同过章 → 不算从未同章", not any("顾北" in p for p in pairs), pairs)
    # 门槛：不足 10 章不启用
    short_rows = rows
    check("全书不足 10 章 → 不出断线", C.detect_dropouts(short_rows, chapters[:9]) == [])
    # 出现 8 章但只缺 4 章 → 不报（用 12 章的变体）
    chapters12 = [mk_chapter(i, ["顾北看着。" if i <= 8 else "没有人说话。"])
                  for i in range(1, 13)]
    _c12, rows12 = C.build_matrix_rows(chapters12, ["顾北"], {})
    check("缺 4 章（<5）不报断线", C.detect_dropouts(rows12, chapters12) == [])
    # 出现 7 章、缺 5 章 → span <8 不报
    chapters13 = [mk_chapter(i, ["顾北看着。" if i <= 7 else "没有人说话。"])
                  for i in range(1, 14)]
    _c13, rows13 = C.build_matrix_rows(chapters13, ["顾北"], {})
    check("出现 7 章（<8）不报断线", C.detect_dropouts(rows13, chapters13) == [])


def _foreshadow_fixture(tmp):
    write(tmp, "data/outline/global.md", "\n".join([
        "# 测试书",
        "## 伏笔清单",
        "- f001 | 起 | 埋：船头的灯五年只灭过两次 | 收：第 3 章 | 状态：未回收",
        "- f002 | 起 | 埋：门后那盏灯 | 收：第 3 章 | 状态：未回收",
        "- f003 | 起 | 埋：抽屉里的旧钥匙 | 收：第 3 章 | 状态：未回收",
        "- f004 | 起 | 埋：不存在的章号 | 收：第 3 章 | 状态：未回收",
        "",
    ]))
    # 章大纲没有钩子 → 只产生整体清单的 4 条
    write(tmp, "data/outline/chapters/01.md", "## 第1章\n\n- 核心事件：x\n")
    write(tmp, "data/chapters/raw/01.md", "船头的灯五年只灭过两次。\n")
    write(tmp, "data/chapters/raw/02.md", "第二章正文。\n")
    write(tmp, "data/chapters/raw/03.md", "第三章正文。\n")
    write(tmp, "data/state/foreshadow_status.json", json.dumps({
        "f001": {"status": "open", "plantedChapter": 1, "evidence": "船头的灯五年只灭过两次"},
        "f002": {"status": "open", "plantedChapter": 1, "evidence": "这句原句根本不在正文里"},
        "f003": {"status": "open", "plantedChapter": 1},
        "f004": {"status": "open", "plantedChapter": 99, "evidence": "x"},
    }, ensure_ascii=False, indent=2))


def case_foreshadow():
    print("\n[5] 伏笔记录：章号存在 + 埋点原文回验 + 无原句如实跳过")
    tmp = Path(tempfile.mkdtemp(prefix="nf_cl_fs_"))
    try:
        _foreshadow_fixture(tmp)
        items = FS.collect(outline_dir=tmp / "data/outline/chapters",
                           global_outline=tmp / "data/outline/global.md",
                           status_path=tmp / "data/state/foreshadow_status.json",
                           stale_after=30, latest_chapter=3)["items"]
        by = {i["id"]: i for i in items}
        check("人工记录里的 evidence/plantedChapter 透传进 collect",
              by["f001"].get("planted") == 1 and by["f001"].get("evidence") == "船头的灯五年只灭过两次",
              by.get("f001"))
        check("没写 evidence 的条目保持无字段", "evidence" not in by["f003"], by["f003"])
        try:
            md = FS.render_markdown(FS.collect(
                outline_dir=tmp / "data/outline/chapters",
                global_outline=tmp / "data/outline/global.md",
                status_path=tmp / "data/state/foreshadow_status.json",
                stale_after=30, latest_chapter=3))
            _render_ok = "f001" in md and "第 1 章" in md
        except Exception as e:                              # noqa: BLE001
            _render_ok = False
            md = "%s: %s" % (type(e).__name__, e)
        check("补了 plantedChapter 后 render_markdown 仍不崩（idle 不是 None）",
              _render_ok, md)
        payload = C.run(tmp)
        fs = {f["rule"]: f for f in payload["findings"]}
        check("原文在埋点章 → 无 foreshadow-evidence 告警",
              not any(f["rule"] == "foreshadow-evidence" and "f001" in f["title"]
                      for f in payload["findings"]))
        ev = [f for f in payload["findings"] if f["rule"] == "foreshadow-evidence"]
        check("原文全书找不到 → foreshadow-evidence 错误", len(ev) == 1 and "f002" in ev[0]["title"],
              ev)
        led = [f for f in payload["findings"] if f["rule"] == "foreshadow-ledger"]
        check("埋点章号不存在 → foreshadow-ledger 错误", len(led) == 1 and "f004" in led[0]["title"],
              led)
        st = payload["foreshadow"]["stats"]
        check("统计：2 条有原句（1 对 1 错）/ 1 条无原句 / 1 条章号坏 / 3 条有埋点章",
              st.get("evidence_checked") == 2 and st.get("evidence_ok") == 1
              and st.get("evidence_missing") == 1 and st.get("broken") == 2
              and st.get("with_planted") == 3, st)
        check("notes 明说无原句的条数（不冒充已核）",
              any("埋点原句" in n and "没有" in n and "1" in n for n in payload["notes"]),
              payload["notes"])

        # set_status 不能把 evidence/plantedChapter 抹掉
        old_path = FS.STATUS_PATH
        try:
            FS.STATUS_PATH = tmp / "data/state/foreshadow_status.json"
            ok, msg = FS.set_status(
                "f001", "closed", "已回收",
                outline_dir=tmp / "data/outline/chapters",
                global_outline=tmp / "data/outline/global.md",
                status_path=tmp / "data/state/foreshadow_status.json",
                stale_after=30, latest_chapter=3)
            check("set_status 成功", ok, msg)
            after = json.loads((tmp / "data/state/foreshadow_status.json").read_text(encoding="utf-8"))
            check("set_status 后 evidence/plantedChapter 仍在",
                  after["f001"].get("evidence") == "船头的灯五年只灭过两次"
                  and after["f001"].get("plantedChapter") == 1
                  and after["f001"].get("status") == "closed", after["f001"])
        finally:
            FS.STATUS_PATH = old_path

        # planted=None 的整体清单条目（没有人工补章号）不误报
        (tmp / "data/state/foreshadow_status.json").write_text("{}", encoding="utf-8")
        p2 = C.run(tmp)
        check("planted=None 的条目不被当章号 0 误报",
              not any(f["rule"] == "foreshadow-ledger" for f in p2["findings"]),
              [f for f in p2["findings"] if f["rule"] == "foreshadow-ledger"])
        check("无埋点章号时 notes 明说 4 条未回验，不冒充已核",
              p2["foreshadow"]["stats"].get("no_planted") == 4
              and any("4 条" in n and "没有埋点章号" in n for n in p2["notes"]),
              p2["notes"])

        # 记埋点原句：空原句/没章号先拒；带章号+原句 → collect 透传 → 原文回验对上
        old_path = FS.STATUS_PATH
        try:
            FS.STATUS_PATH = tmp / "data/state/foreshadow_status.json"
            kw = dict(outline_dir=tmp / "data/outline/chapters",
                      global_outline=tmp / "data/outline/global.md",
                      status_path=tmp / "data/state/foreshadow_status.json",
                      stale_after=30, latest_chapter=3)
            ok_empty, msg_empty = FS.set_evidence("f003", "   ", 1, **kw)
            check("空原句被拒（空着就保持未核对）",
                  not ok_empty and "不能为空" in msg_empty, msg_empty)
            ok_noch, msg_noch = FS.set_evidence("f003", "船头的灯五年只灭过两次", None, **kw)
            check("没有埋点章号时先拒（否则无从核对）",
                  not ok_noch and "章号" in msg_noch, msg_noch)
            ok_ev, msg_ev = FS.set_evidence("f003", "船头的灯五年只灭过两次", 1, **kw)
            check("带埋点章号可以记原句", ok_ev, msg_ev)
            p3 = C.run(tmp)
            st3 = p3["foreshadow"]["stats"]
            check("记下原句后进入原文回验并核对对上",
                  st3.get("evidence_checked") == 1 and st3.get("evidence_ok") == 1
                  and st3.get("broken") == 0, st3)
            after3 = json.loads((tmp / "data" / "state" / "foreshadow_status.json")
                                .read_text(encoding="utf-8"))
            check("状态文件里记下 evidence + plantedChapter",
                  after3["f003"].get("evidence") == "船头的灯五年只灭过两次"
                  and after3["f003"].get("plantedChapter") == 1, after3["f003"])
        finally:
            FS.STATUS_PATH = old_path
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def case_baseline():
    print("\n[6] 对比起点：指纹不含行号 / 新增 / 已解决 / 未变")
    a = {"rule": "name-drift", "file": "a.md", "line": 13, "title": "疑似名字变体：顾白"}
    b = {"rule": "name-drift", "file": "a.md", "line": 27, "title": "疑似名字变体：顾白"}
    check("行号平移不算新问题", C.fingerprint(a) == C.fingerprint(b))
    base = C.build_baseline({"chapter_count": 3, "findings": [
        {"rule": "name-drift", "file": "a.md", "line": 1, "title": "问题甲", "severity": "error"},
        {"rule": "name-drift", "file": "b.md", "line": 2, "title": "问题乙", "severity": "warn"},
    ]})
    current = [
        {"rule": "name-drift", "file": "a.md", "line": 5, "title": "问题甲", "severity": "error"},
        {"rule": "repeated-sentence", "file": "c.md", "line": 1, "title": "问题丙", "severity": "warn"},
    ]
    d = C.diff_baseline(base, current)
    check("新增 1", len(d["added"]) == 1 and d["added"][0]["title"] == "问题丙", d)
    check("已解决 1", len(d["fixed"]) == 1 and d["fixed"][0]["title"] == "问题乙", d)
    check("未变 1（问题甲只变了行号）", d["unchanged"] == 1, d)

    tmp = Path(tempfile.mkdtemp(prefix="nf_cl_base_"))
    try:
        write(tmp, "data/chapters/raw/01.md", "好的。\n")
        write(tmp, "data/setting/setting.json", json.dumps({"characters": [{"name": "顾北"}]}))
        p1 = C.run(tmp)
        check("无对比起点时 baseline_diff=None", p1["baseline_diff"] is None)
        saved = C.save_baseline(tmp, C.run(tmp))
        check("save_baseline 落盘", (tmp / C.BASELINE_REL).is_file())
        check("基线带 saved_at/chapter_count/findings", saved["chapter_count"] == 1
              and isinstance(saved["findings"], list), saved)
        p2 = C.run(tmp)
        check("存过基线后 run 带 baseline_diff", p2["baseline_diff"] is not None,
              p2["baseline_diff"])
        check("刚存完：新增 0 / 已解决 0 / 未变 = 全部",
              p2["baseline_diff"]["added"] == [] and p2["baseline_diff"]["fixed"] == []
              and p2["baseline_diff"]["unchanged"] == len(p2["findings"]))
        # 再存一次会留历史备份
        C.save_baseline(tmp, p2)
        hist = list((tmp / C.BASELINE_HISTORY_REL).glob("consistency_baseline_*.json"))
        check("再次保存前先备份旧基线", len(hist) >= 1, hist)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def case_snapshot():
    print("\n[6b] 每章写完后自动复查快照")
    tmp = Path(tempfile.mkdtemp(prefix="nf_cl_snap_"))
    try:
        write(tmp, "data/chapters/raw/01.md", "好的。\n")
        write(tmp, "data/setting/setting.json", json.dumps({"characters": [{"name": "顾北"}]}))
        check("没有快照时 load_snapshot=None", C.load_snapshot(tmp) is None)
        snap = C.save_snapshot(tmp, trigger="stage4", chapter=1)
        check("save_snapshot 落盘到 data/state/consistency/latest.json",
              (tmp / C.SNAPSHOT_REL).is_file())
        check("快照带触发来源/章号/摘要/发现",
              snap.get("trigger") == "stage4" and snap.get("chapter") == 1
              and isinstance(snap.get("summary"), dict)
              and isinstance(snap.get("findings"), list), snap)
        check("快照不存出场矩阵全文", "matrix" not in snap)
        loaded = C.load_snapshot(tmp)
        check("load_snapshot 读回同章号与摘要",
              loaded and loaded.get("chapter") == 1
              and loaded.get("summary") == snap.get("summary"), loaded)
        C.save_snapshot(tmp, trigger="stage4", chapter=2)
        hist = list((tmp / C.SNAPSHOT_HISTORY_REL).glob("consistency_latest_*.json"))
        check("第二次保存前先备份旧快照", len(hist) >= 1, hist)
        check("无快照/坏快照都返回 None 不抛",
              C.load_snapshot(tmp / "none") is None)
        write(tmp, "data/state/consistency/latest.json", "{bad json")
        check("坏 JSON 返回 None 不抛", C.load_snapshot(tmp) is None)
        # stage4 接线是静态事实：_finalize 里真的调用 _consistency_report(n)
        src = (ROOT / "scripts" / "stage4_writing.py").read_text(encoding="utf-8")
        check("stage4 _finalize 每章后调用 _consistency_report(n)",
              "def _consistency_report(" in src and "_consistency_report(n)" in src)
        panel = (ROOT / "console" / "src" / "ConsistencyLintPanel.vue").read_text(encoding="utf-8")
        check("一致性面板展示上次自动复查",
              "latest_snapshot" in panel and "上次自动复查" in panel)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def case_empty():
    print("\n[7] 空工作区：如实说“读不到”，不报假通过")
    tmp = Path(tempfile.mkdtemp(prefix="nf_cl_empty_"))
    try:
        payload = C.run(tmp)
        check("空章节 → chapter_count=0 / findings=[]",
              payload["chapter_count"] == 0 and payload["findings"] == [])
        check("notes 明说没有章节正文（不等于通过）",
              any("读不到不等于通过" in n for n in payload["notes"]), payload["notes"])
        check("矩阵 / 从未同章为空", payload["matrix"]["rows"] == [] and payload["never_met"] == [])
        check("不抛异常（空设定集也照常返回）", isinstance(payload["lore"]["character_count"], int))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    print("=" * 70)
    print("一致性检查（Python 增量规则）自检")
    print("=" * 70)
    case_basics()
    case_repeat()
    case_name_drift()
    case_matrix_and_dropout()
    case_foreshadow()
    case_baseline()
    case_snapshot()
    case_empty()
    print("\n" + "=" * 70)
    print("结果：%d 通过 / %d 失败" % (len(PASS), len(FAIL)))
    if FAIL:
        for name in FAIL:
            print("  - " + name)
    print("=" * 70)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
