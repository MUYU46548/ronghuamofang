# -*- coding: utf-8 -*-
"""讨论 AI 一轮的多方案：2–4 个改法 + 四行差异（2026-12-21 · DKE v14 吸收）。

判据（每条都能变红）：
- P1 parse_turn：options 可省；2–4 条合法；四行键（剧情/角色/伏笔账/代价）齐全；
     缺省 id 补 A/B、risk_flags 归一、insufficient_basis 认 true/false 字符串。
- P2 非法 options 整轮拒收（bad_payload）：1 条 / 5 条 / 非数组 / 缺 label /
     缺四行键之一 / 空值 / risk_flags 不是数组 —— 半个方案卡比没有更误导。
- P3 run_turn：action=none 时也能落 options（不是只在有 action 时存）；
     `.actions.json` 顶层 options 按 round 幂等；`.ai.json` 与返回值带 options。
- P4 /discuss/read：最近一次 AI 轮带方案才返回；下一轮 AI 不给方案后旧方案隐藏
     （不冒充当前候选）；再下一轮带方案又回来。
- P5 书级作用域 "book" 也能记录 / 读取（不复制 record_suggestion 的 int() 硬转坑）。
- P6 界面入口：章级 / 书级讨论都挂 DiscussOptions 组件，四行键在组件里；
     作者帮助与提示词（含出厂副本）同步写明。

用法：python tests/unit/test_discuss_options.py
"""
import io
import json
import sys
import tempfile
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import nf_api                                                # noqa: E402
from utils import discuss_actions, discuss_ai, discussion    # noqa: E402
from nf_api_domains import discuss_thread as dom             # noqa: E402

PASS, FAIL = [], []
TOPIC = "第十二段的冲突"
CH = 3
P1 = "他推门进来的时候，屋檐上的水线正连成了串，地上积了一小滩暗色的水。"
P2 = "她把伞收在门边，没有看他，只说了一句：你回来得比信上写的晚了三天。"
BODY = "第 03 章 雨夜\n\n" + P1 + "\n\n" + P2 + "\n"
DIFF_KEYS = ("剧情", "角色", "伏笔账", "代价")


def check(name, cond, detail=None):
    if cond:
        PASS.append(name)
        print("  [PASS] " + name)
    else:
        FAIL.append(name)
        print("  [FAIL] " + name + ("  → %r" % (detail,) if detail is not None else ""))


def prep():
    tmp = Path(tempfile.mkdtemp())
    (tmp / "config").mkdir(parents=True, exist_ok=True)
    (tmp / "data" / "chapters" / "raw").mkdir(parents=True, exist_ok=True)
    (tmp / "data" / "chapters" / "raw" / "03.md").write_text(BODY, encoding="utf-8")
    (tmp / "logs").mkdir(parents=True, exist_ok=True)
    for name in ("system.yaml", "project.yaml"):
        src = ROOT / "config" / name
        if src.exists():
            (tmp / "config" / name).write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
        else:
            (tmp / "config" / name).write_text(
                "book:\n  name: 测试书\n  chapters: 10\n", encoding="utf-8")
    return tmp


def good_options(n=2):
    out = []
    for i in range(n):
        out.append({
            "id": chr(ord("A") + i),
            "label": "改法 %d" % (i + 1),
            "diff4": {k: "%s 的变化 %d" % (k, i + 1) for k in DIFF_KEYS},
            "risk_flags": ["风险 %d" % (i + 1)] if i == 0 else [],
            "insufficient_basis": i == 1 and n == 3,
        })
    return out


def turn_payload(round_no=1, options="default", kind="none", book=False):
    ev = ([{"kind": "outline", "name": "本书大纲", "why": "还没写正文"}]
          if book else [{"kind": "quote", "quote": P1, "why": "开场"}])
    target = {} if kind == "none" else {"para_index": 0, "quote": P1}
    p = {
        "round": round_no, "text": "这一段该收住。", "stance": "push",
        "evidence": ev, "decision": "", "needs_author": True,
        "action": {"kind": kind, "target": target, "why": "把情绪压回场面里"},
    }
    if options == "default":
        p["options"] = good_options(2)
    elif options is not None:
        p["options"] = options
    return p


class StubClient:
    provider = "tokenhub"

    def __init__(self, payload):
        self.payload = payload

    def _post_chat(self, messages, max_tokens=None, **_kw):
        return (json.dumps(self.payload, ensure_ascii=False),
                {"prompt_tokens": 120, "completion_tokens": 60},
                "deepseek-v4-flash", "stop")


class QH:
    """只喂 /discuss/read 需要的 `_query()`。"""

    def __init__(self, q):
        self.q = q

    def _query(self):
        return self.q


def main():
    print("=" * 66)
    print("讨论 AI 一轮的多方案（2–4 个改法 + 四行差异）")
    tmp = prep()
    orig_root = nf_api.ROOT
    nf_api.ROOT = tmp
    try:
        good = turn_payload()
        print("\n【P1】parse_turn：合法 options")
        parsed = discuss_ai.parse_turn(json.dumps(good))
        opts = parsed.get("options") or []
        check("P1a 2 条 options 通过并保留", len(opts) == 2, opts)
        check("P1b 四行键齐全",
              opts and all(all(k in o["diff4"] and o["diff4"][k]
                               for k in DIFF_KEYS) for o in opts), opts)
        check("P1c risk_flags / insufficient_basis 归一",
              opts[0]["risk_flags"] == ["风险 1"]
              and opts[1]["insufficient_basis"] is False, opts)
        no_opts = turn_payload(options=None)
        check("P1d 不给 options → 解析为 []（旧协议向后兼容）",
              discuss_ai.parse_turn(json.dumps(no_opts)).get("options") == [])
        weird = turn_payload()
        weird["options"][0]["insufficient_basis"] = "false"
        weird["options"][0]["risk_flags"] = "单个风险"
        w = discuss_ai.parse_turn(json.dumps(weird))["options"][0]
        check("P1e 字符串 false 认成 False / 单个风险包成数组",
              w["insufficient_basis"] is False and w["risk_flags"] == ["单个风险"], w)
        noid = turn_payload()
        noid["options"][0].pop("id")
        noid["options"][1].pop("id")
        check("P1f 缺 id 自动补 A/B",
              [o["id"] for o in discuss_ai.parse_turn(json.dumps(noid))["options"]] == ["A", "B"])

        print("\n【P2】parse_turn：非法 options 整轮拒收")
        def expect_fail(name, raw):
            try:
                discuss_ai.parse_turn(raw)
            except discuss_ai.DiscussAIError as e:
                check(name, e.kind == "bad_payload", e.kind)
            else:
                check(name, False, "没有抛错")

        one = turn_payload(options=[good["options"][0]])
        expect_fail("P2a 只给 1 个改法 → bad_payload", json.dumps(one))
        five = turn_payload(options=good_options(5))
        expect_fail("P2b 给 5 个改法 → bad_payload", json.dumps(five))
        notlist = turn_payload(options="A,B")
        expect_fail("P2c options 不是数组 → bad_payload", json.dumps(notlist))
        nolabel = turn_payload()
        nolabel["options"][0]["label"] = "  "
        expect_fail("P2d 缺 label → bad_payload", json.dumps(nolabel))
        nokey = turn_payload()
        del nokey["options"][0]["diff4"]["代价"]
        expect_fail("P2e 四行缺“代价”→ bad_payload", json.dumps(nokey))
        empty = turn_payload()
        empty["options"][0]["diff4"]["剧情"] = "   "
        expect_fail("P2f 四行某键为空 → bad_payload", json.dumps(empty))
        badrisk = turn_payload()
        badrisk["options"][0]["risk_flags"] = {"a": 1}
        expect_fail("P2g risk_flags 非数组 → bad_payload", json.dumps(badrisk))

        print("\n【P3】run_turn：action=none 也落 options；幂等；.ai.json / 返回值带")
        discussion.open_thread(CH, TOPIC, "第 3 段要不要收住", root=str(tmp))
        cfg = {"discuss": {"session_keep": 12, "compress_after": 99}}
        p1 = turn_payload(round_no=1, options=good_options(3), kind="none")
        res = discuss_ai.run_turn(StubClient(p1), CH, TOPIC, "", root=str(tmp), cfg=cfg)
        check("P3a action=none 时仍返回 3 个 options",
              len((res or {}).get("options") or []) == 3, res)
        check("P3b 没有单条建议（none 不落 items）",
              (res or {}).get("suggestion") is None, res)
        act_p = discuss_actions.actions_path(CH, TOPIC, str(tmp))
        rec = json.loads(act_p.read_text(encoding="utf-8"))
        rounds = rec.get("options") or []
        check("P3c .actions.json 顶层 options 记了 round 1 / 3 条",
              len(rounds) == 1 and rounds[0].get("round") == 1
              and len(rounds[0].get("options") or []) == 3, rec)
        check("P3d items 仍是空数组（方案没混进可执行建议）",
              rec.get("items") == [], rec.get("items"))
        discuss_actions.record_options(CH, TOPIC, dict(p1, round=1), root=str(tmp))
        rec2 = json.loads(act_p.read_text(encoding="utf-8"))
        check("P3e 同一轮重跑幂等（不叠加）",
              len(rec2.get("options") or []) == 1, rec2.get("options"))
        aij = json.loads(discussion.ai_payload_path(CH, TOPIC, str(tmp)).read_text(encoding="utf-8"))
        check("P3f .ai.json 带 options",
              len(aij.get("options") or []) == 3, aij.get("options"))

        print("\n【P4】/discuss/read：只认最近一次 AI 轮；旧方案不冒充当前")
        st, body = dom.handle_discuss_read(QH({"chapter": ["3"], "topic": [TOPIC]}))
        check("P4a read 200 且带 options 记录",
              st == 200 and (body.get("options") or {}).get("round") == 1
              and len((body.get("options") or {}).get("options") or []) == 3,
              body.get("options"))
        p2 = turn_payload(round_no=2, options=None, kind="none")
        res2 = discuss_ai.run_turn(StubClient(p2), CH, TOPIC, "", root=str(tmp), cfg=cfg)
        st2, body2 = dom.handle_discuss_read(QH({"chapter": ["3"], "topic": [TOPIC]}))
        check("P4b 下一轮 AI 不给方案 → 旧方案隐藏（read.options 为空）",
              res2.get("round") == 2 and st2 == 200 and body2.get("options") == {},
              body2.get("options"))
        p3 = turn_payload(round_no=3, options=good_options(2), kind="none")
        discuss_ai.run_turn(StubClient(p3), CH, TOPIC, "", root=str(tmp), cfg=cfg)
        st3, body3 = dom.handle_discuss_read(QH({"chapter": ["3"], "topic": [TOPIC]}))
        check("P4c 再一轮带方案 → 回来的是新轮（round 3 / 2 条）",
              st3 == 200 and (body3.get("options") or {}).get("round") == 3
              and len((body3.get("options") or {}).get("options") or []) == 2,
              body3.get("options"))
        rec3 = json.loads(act_p.read_text(encoding="utf-8"))
        check("P4d rounds 里保留历史 1 / 3（按 round 覆盖，不重复）",
              [r.get("round") for r in (rec3.get("options") or [])] == [1, 3],
              rec3.get("options"))

        print("\n【P5】书级作用域 book：记录与读取（不做 int 硬转）")
        btopic = "写什么"
        discussion.open_thread("book", btopic, "这本书想写什么", root=str(tmp))
        bp = turn_payload(round_no=1, options=good_options(2), kind="none", book=True)
        bres = discuss_ai.run_turn(StubClient(bp), "book", btopic, "", root=str(tmp), cfg=cfg)
        check("P5a 书级 run_turn 落出 2 个 options",
              len((bres or {}).get("options") or []) == 2, bres)
        bpath = discuss_actions.actions_path("book", btopic, str(tmp))
        check("P5b 书级 actions 文件存在且 round=1",
              bpath.exists()
              and (json.loads(bpath.read_text(encoding="utf-8")).get("options") or [{}])[0].get("round") == 1,
              bpath)
        bst, bbody = dom.handle_discuss_read(QH({"chapter": ["book"], "topic": [btopic]}))
        check("P5c 书级 /discuss/read 带回 2 个 options",
              bst == 200 and len((bbody.get("options") or {}).get("options") or []) == 2,
              bbody.get("options"))
        check("P5d list_options('book') 能读到",
              len(discuss_actions.list_options("book", btopic, str(tmp)).get("options") or []) == 2)

        print("\n【P6】界面入口与文案（静态判据）")
        comp = (ROOT / "console" / "src" / "components" / "DiscussOptions.vue").read_text(encoding="utf-8")
        check("P6a 组件含四行键", all(('"%s"' % k) in comp for k in DIFF_KEYS), "")
        check("P6b 组件含风险 / 依据不足标", "risk_flags" in comp and "insufficient_basis" in comp)
        tp = (ROOT / "console" / "src" / "DiscussThreadPanel.vue").read_text(encoding="utf-8")
        bp_ui = (ROOT / "console" / "src" / "DiscussBookPanel.vue").read_text(encoding="utf-8")
        check("P6c 章级讨论挂 DiscussOptions",
              "DiscussOptions" in tp and 'v-if="options.length"' in tp and "d.options" in tp)
        check("P6d 书级讨论挂 DiscussOptions",
              "DiscussOptions" in bp_ui and 'v-if="options.length"' in bp_ui and "d.options" in bp_ui)
        help_md = (ROOT / "console" / "src" / "help" / "10-discuss.md").read_text(encoding="utf-8")
        check("P6e 作者帮助写了 2–4 个改法与四行", "2–4 个改法" in help_md and "伏笔账" in help_md)
        prompt = (ROOT / "prompts" / "discuss_ai.md").read_text(encoding="utf-8")
        factory = (ROOT / "prompts" / "factory" / "discuss_ai.md").read_text(encoding="utf-8")
        check("P6f 提示词写清 options 规则，出厂副本逐字一致",
              '"options"' in prompt and "2–4" in prompt
              and all(k in prompt for k in DIFF_KEYS)
              and prompt == factory, "")
    finally:
        nf_api.ROOT = orig_root

    print("-" * 66)
    print("通过 %d / 失败 %d" % (len(PASS), len(FAIL)))
    if FAIL:
        print("未通过：" + "、".join(FAIL))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
