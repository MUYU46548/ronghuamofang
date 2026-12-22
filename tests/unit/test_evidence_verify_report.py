# -*- coding: utf-8 -*-
"""讨论引文逐条核验报告（evidence_verify_report，2026-12-22）。

钉住：
- 只读：不改讨论稿/.ai.json/正文；不改变 verify_evidence 的整轮丢弃规则；
- 逐条列出 verified 状态（exact / prefix12 / unverified / not_applicable / no_body）；
- 同时显示当时落盘状态（stored_verified），正文变了能看出变化；
- 全失配线程标 all_quotes_missed；书级/无 payload 如实说清。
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

from utils import discuss_ai, evidence_verify_report as R          # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                          ("  -> " + str(detail)[:220]) if (detail and not cond) else ""))


BODY = ("他推门进来的时候，屋檐上的水线正连成了串，地上积了一小滩暗色的水。\n\n"
        "她把杯子放下，杯底和木桌碰出很轻的一响，茶水晃了一圈。\n")
GOOD = "他推门进来的时候，屋檐上的水线正连成了串"
TAIL = "他推门进来的时候，屋檐上的水线正连成了圈"   # 前 12 字命中
BAD = "他推开门，看见雨里站着一个人。"


def _thread(root, chapter, topic, payload, md=True):
    d = root / "data" / "discuss" / ("%02d" % int(chapter) if isinstance(chapter, int) else str(chapter))
    d.mkdir(parents=True, exist_ok=True)
    if md:
        (d / (topic + ".md")).write_text("# " + topic + "\n", encoding="utf-8")
    (d / (topic + ".ai.json")).write_text(json.dumps(payload, ensure_ascii=False),
                                          encoding="utf-8")


def main():
    tmp = Path(tempfile.mkdtemp(prefix="nf_evreport_"))
    try:
        raw = tmp / "data" / "chapters" / "raw" / "03.md"
        raw.parent.mkdir(parents=True)
        raw.write_text(BODY, encoding="utf-8")
        _thread(tmp, 3, "结局要不要开信", {
            "round": 2, "model": "fake", "at": "2026-12-22T10:00:00", "stance": "push",
            "evidence": [
                {"kind": "quote", "quote": GOOD, "why": "开场", "verified": True},
                {"kind": "quote", "quote": TAIL, "why": "容错", "verified": True},
                {"kind": "quote", "quote": BAD, "why": "编的", "verified": True},
                {"kind": "setting", "name": "角色卡", "why": "设定", "verified": True},
            ],
            "verify": {"quotes": 3, "verified": 2, "body_layer": "raw"},
        })
        _thread(tmp, 3, "全失配", {
            "round": 1, "model": "fake", "at": "2026-12-22T10:01:00",
            "evidence": [{"kind": "quote", "quote": BAD, "why": "全是编的", "verified": True}],
        })
        # 有 md 没有 .ai.json（老讨论：没有结构化产物）
        d3 = tmp / "data" / "discuss" / "03"
        (d3 / "老讨论.md").write_text("# 老讨论\n", encoding="utf-8")
        # 书级讨论：quote 不适用
        _thread(tmp, "book", "写什么", {
            "round": 1, "evidence": [{"kind": "quote", "quote": GOOD, "why": "开写前"}],
        })
        # 第 4 章没有正文 -> no_body
        _thread(tmp, 4, "缺正文", {
            "round": 1, "evidence": [{"kind": "quote", "quote": GOOD, "why": "x"}],
        })

        before = {p: p.read_bytes() for p in tmp.rglob("*") if p.is_file()}
        print("\n[1] 逐条核验状态")
        rep = R.build(tmp, chapter=3)
        by_topic = {t["topic"]: t for t in rep["threads"]}
        t = by_topic.get("结局要不要开信") or {}
        ev = t.get("evidence") or []
        check("找到该章 3 个讨论（含无 payload 的老讨论）",
              len(rep["threads"]) == 3, [x["topic"] for x in rep["threads"]])
        check("exact 命中 -> verified=True / matched",
              ev and ev[0].get("verified") is True and ev[0].get("status") == "matched"
              and ev[0].get("method") == "exact", ev[:1])
        check("前 12 字容错 -> verified=True / prefix12",
              len(ev) > 1 and ev[1].get("verified") is True
              and ev[1].get("method") == "prefix12", ev[:2])
        check("坏引文 -> verified=False / unverified",
              len(ev) > 2 and ev[2].get("verified") is False
              and ev[2].get("status") == "unverified", ev[2:3])
        check("stored_verified=True 与当前 False 的差异被标注",
              len(ev) > 2 and ev[2].get("changed_since_turn") is True, ev[2:3])
        check("非 quote -> not_applicable / verified=None",
              len(ev) > 3 and ev[3].get("status") == "not_applicable"
              and ev[3].get("verified") is None, ev[3:4])
        check("小结：3 quote / 2 verified / 1 unverified / 1 非引文",
              (t.get("summary") or {}).get("quote") == 3
              and t.get("summary", {}).get("verified") == 2
              and t.get("summary", {}).get("unverified") == 1
              and t.get("summary", {}).get("not_applicable") == 1,
              t.get("summary"))
        allmiss = by_topic.get("全失配") or {}
        check("全失配线程标 all_quotes_missed",
              (allmiss.get("summary") or {}).get("all_quotes_missed") is True,
              allmiss.get("summary"))
        check("老讨论（无 .ai.json）如实标 has_payload=False",
              by_topic.get("老讨论", {}).get("has_payload") is False
              and "还没有结构化" in by_topic.get("老讨论", {}).get("note", ""))

        print("\n[2] 只读 + 书级/缺正文")
        check("[书级] quote 标 not_applicable",
              (next(x for x in R.build(tmp, chapter="book")["threads"]
                    if x["topic"] == "写什么")["evidence"][0]["status"]) == "not_applicable")
        r4 = R.build(tmp, chapter=4)
        check("没正文的章 -> no_body（不是通过）",
              r4["threads"][0]["evidence"][0]["status"] == "no_body"
              and r4["threads"][0]["evidence"][0]["verified"] is False,
              r4["threads"][0]["evidence"][0])
        check("报告只读：build 前后盘上文件字节一致",
              {p: p.read_bytes() for p in tmp.rglob("*") if p.is_file()} == before)
        md = R.render_markdown(rep)
        check("Markdown 含只读声明与逐条 verified 列",
              "只读" in md and "verified" in md,
              md[:120])

        print("\n[3] 硬规则没动：verify_evidence 仍整轮丢弃")
        bad_payload = {"text": "x", "stance": "push", "evidence": [
            {"kind": "quote", "quote": BAD, "why": "编的"}],
            "action": {"kind": "none", "target": {}, "why": ""},
            "decision": "", "options": [], "needs_author": True}
        try:
            discuss_ai.verify_evidence(bad_payload, 3, tmp)
            raised = False
        except discuss_ai.DiscussAIError as earlier:
            raised = earlier.kind == "missing_quote"
        check("全失配仍抛 missing_quote（原行为）", raised)
        good = dict(bad_payload, evidence=[{"kind": "quote", "quote": GOOD, "why": "ok"}])
        _p, report = discuss_ai.verify_evidence(good, 3, tmp)
        check("正常引文照常通过", report.get("verified") == 1, report)

        print("\n[4] API 出口")
        try:
            import nf_api
            from nf_api_domains import discuss_thread as dom
            class H:
                def _query(self):
                    return {"chapter": ["03"], "topic": ["结局要不要开信"]}
            old = nf_api.ROOT
            try:
                nf_api.ROOT = tmp
                code, data = dom.handle_discuss_evidence_report(H())
            finally:
                nf_api.ROOT = old
            check("GET /discuss/evidence-report 200 + 只读报告",
                  code == 200 and data.get("read_only") is True
                  and any(t["topic"] == "结局要不要开信" for t in data.get("threads") or []),
                  (code, data.get("threads", [])[:1]))
        except Exception as exc:                                # noqa: BLE001
            check("API 出口可调", False, "%s: %s" % (type(exc).__name__, exc))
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
