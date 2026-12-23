# -*- coding: utf-8 -*-
"""章后检查（12-13 报告卡 4）回归（2026-12-22）。

钉住：
1. 只把作者勾选的规则/状态记录放进提示词；未勾选的规则、记录和章节不出现；
2. 六条检查纪律都在提示词里；世界规则连同全部原始字段（例外/强制方式/优先级）；
3. 固定章节版本：给 revision_id 时用旧版快照校验，不受之后正文变化影响；
4. 假模型返回的错误引文、错误位置、未勾选来源被丢弃并计数；
5. 心理状态建议最多一条，其余三类只返回疑点；
6. 检查不改任何记录/正文/设定（整棵测试目录字节不变）；
7. 资料范围由作者勾选决定；只接受未作废且类别相符的状态变化；空选择不调模型。

用法：python tests/unit/test_chapter_check.py
"""
import hashlib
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

from utils import chapter_check as C                              # noqa: E402
from utils import chapter_records as CR                           # noqa: E402
from utils import evidence_anchor as EA                           # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                          ("  -> " + str(detail)[:240]) if (detail and not cond) else ""))


def _tree_hash(root):
    out = {}
    for p in sorted(Path(root).rglob("*")):
        if p.is_file():
            out[str(p.relative_to(root)).replace("\\", "/")] = hashlib.sha256(
                p.read_bytes()).hexdigest()
    return out


def _q(text, quote):
    return text.find(quote)


def _fixture():
    tmp = Path(tempfile.mkdtemp(prefix="nf_chapter_check_"))
    for d in ("data/setting", "data/chapters/raw", "data/state", "config"):
        (tmp / d).mkdir(parents=True, exist_ok=True)
    (tmp / "data/setting/setting.json").write_text(json.dumps({
        "characters": [
            {"id": "c001", "name": "岑渡", "role": "引航员"},
            {"id": "c002", "name": "周砚清", "role": "巡夜人"},
            {"id": "c003", "name": "沈灯", "role": "记录员"},
        ],
        "world": {
            "locations": [{"id": "loc1", "name": "灰闸口"}],
            "items": [{"id": "i001", "name": "旧钥匙"}, {"id": "i002", "name": "银徽"}],
            "factions": [{"id": "f001", "name": "灯枢堂"}],
            "magic_system": [],
            "rules": [
                {"id": "r-global", "name": "配给制", "statement": "货币已废除；一切供给按配额发放。",
                 "scope_type": "global", "enforcement": "违反即废稿",
                 "exceptions": [{"condition": "战时紧急", "effect": "可临时以物易物"}],
                 "rule_order": 1},
                {"id": "r-night", "name": "夜间宵禁", "statement": "入夜后不得在闸口外点灯。",
                 "scope_type": "global", "enforcement": "警告", "exceptions": [], "rule_order": 2},
            ],
        },
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    (tmp / "config/world_rules.yaml").write_text(
        "rules:\n  - id: r-config\n    name: 机器人执行\n"
        "    statement: 执行层以机器人为准\n    forbidden: [人工搬运]\n    severity: warn\n",
        encoding="utf-8")
    q1 = {
        "a": "岑渡在灰闸口捡到旧钥匙。",
        "b": "他把旧钥匙收进衣袋。",
        "c": "周砚清在灯枢堂门口等他。",
        "d": "灯枢堂主把银徽交给沈灯。",
    }
    q2 = {
        "a": "岑渡把旧钥匙交给周砚清。",
        "b": "周砚清把银徽交给沈灯。",
        "c": "沈灯对岑渡说他会离开。",
        "d": "岑渡心里从平静变成警觉。",
    }
    text1 = "第一章\n" + "\n".join(q1.values()) + "\n"
    text2 = "第二章\n" + "\n".join(q2.values()) + "\n"
    (tmp / "data/chapters/raw/01.md").write_text(text1, encoding="utf-8")
    (tmp / "data/chapters/raw/02.md").write_text(text2, encoding="utf-8")
    ids = {}

    def sc(key, chapter, kind, subject, quote, **kw):
        ok, rec = CR.save_state_change(tmp, chapter=chapter, kind=kind, subject_id=subject,
                                       quote=quote, confirmed=True, **kw)
        assert ok, rec
        ids[key] = rec["id"]

    sc("mental_c001", 1, "mental", "character:c001", q1["a"],
       from_value="平静", to_value="警觉")
    sc("mental_c002", 1, "mental", "character:c002", q1["c"],
       from_value="困惑", to_value="戒备")
    sc("rel_c001_c002", 1, "relationship", "character:c001", q1["c"],
       object_id="character:c002", from_value="信任", to_value="戒备")
    sc("rel_c002_c003", 1, "relationship", "character:c002", q1["d"],
       object_id="character:c003", from_value="协作", to_value="竞争")
    sc("own_i001", 1, "ownership", "item:i001", q1["b"],
       from_value="character:c001", to_value="character:c002")
    sc("own_i002", 1, "ownership", "item:i002", q1["d"],
       from_value="character:c002", to_value="character:c003")
    # 当前章（第 2 章）的记录：好记录，但检查第 2 章时不能当“已有的往章资料”。
    sc("own_ch2", 2, "ownership", "item:i001", q2["b"],
       from_value="character:c002", to_value="character:c001")
    return tmp, text1, text2, q1, q2, ids


def _selection(ids):
    return {
        "world_rules": ["rule:r-global"],
        "item_ownership": [ids["own_i001"]],
        "relationship_state": [ids["rel_c001_c002"]],
        "mental_state": [ids["mental_c001"]],
    }


def _good_response(text2, q2, ids):
    return {
        "findings": {
            "world_rules": [
                {"message": "配给制下出现货币交易", "source_ids": ["rule:r-global"],
                 "quote": q2["a"], "start": _q(text2, q2["a"])},
                {"message": "引用了未勾选的规则", "source_ids": ["rule:r-night"],
                 "quote": q2["a"], "start": _q(text2, q2["a"])},
                {"message": "错误引文", "source_ids": ["rule:r-global"],
                 "quote": "这句话不在正文里", "start": 0},
                {"message": "位置错一位", "source_ids": ["rule:r-global"],
                 "quote": q2["b"], "start": _q(text2, q2["b"]) + 1},
            ],
            "item_ownership": [
                {"message": "银徽归属与记录不符", "source_ids": [ids["own_i001"]],
                 "quote": q2["b"], "start": _q(text2, q2["b"])},
                {"message": "没有给来源", "source_ids": [],
                 "quote": q2["a"], "start": _q(text2, q2["a"])},
            ],
            "relationship_state": [
                {"message": "两人关系与记录不符", "source_ids": [ids["rel_c001_c002"]],
                 "quote": q2["c"], "start": _q(text2, q2["c"])},
            ],
            "mental_state": [
                {"message": "心理状态与记录不符", "source_ids": [ids["mental_c001"]],
                 "quote": q2["d"], "start": _q(text2, q2["d"])},
            ],
        },
        "mental_state_suggestion": {
            "character_id": "character:c001", "state": "疑虑",
            "quote": q2["a"], "start": _q(text2, q2["a"]),
        },
    }


class FakeClient:
    def __init__(self, text, finish="stop", model="fake-checker", usage=None):
        self.text = text
        self.finish = finish
        self.model = model
        self.usage = usage or {"prompt_tokens": 1200, "completion_tokens": 320}
        self.calls = []

    def _post_chat(self, messages, temperature=None, max_tokens=None):
        self.calls.append({"messages": messages, "max_tokens": max_tokens})
        return self.text, self.usage, self.model, self.finish


def _err(fn):
    try:
        fn()
        return None
    except C.CheckError as e:
        return str(e)
    except Exception as e:                                   # noqa: BLE001
        return "OTHER: %s: %s" % (type(e).__name__, e)


def main():
    tmp = Path(tempfile.mkdtemp(prefix="nf_chapter_check_main_"))
    tmp2 = None
    try:
        base, text1, text2, q1, q2, ids = _fixture()
        # 把 fixture 放到 tmp 下（_fixture 自己建了另一个根，这里复用它的根）
        shutil.rmtree(tmp, ignore_errors=True)
        tmp = base
        sel = _selection(ids)
        sel_texts = {
            "rule": "配给制", "rule_ex": "战时紧急", "rule_other": "夜间宵禁",
            "rule_config": "机器人执行",
        }

        print("\n[1] 固定版本 + 只勾选资料进提示词")
        plan = C.build_request(tmp, chapter=2, selection=sel)
        rev = plan.get("revision") or {}
        rev1 = rev.get("revision_id")
        hash1 = rev.get("content_hash")
        check("固定章版本：第 2 章 ch02 / v1 / revision_id / hash",
              rev.get("chapter") == 2 and rev.get("chapter_id") == "ch02"
              and rev.get("version") == 1 and bool(rev1)
              and hash1 == EA.sha256_text(text2), rev)
        msgs = plan.get("messages") or []
        prompt = "\n".join(str(m.get("content") or "") for m in msgs)
        check("messages 是 system + user 两条",
              len(msgs) == 2 and msgs[0].get("role") == "system"
              and msgs[1].get("role") == "user")
        check("包含六条检查纪律",
              all(s in prompt for s in (
                  "不要扩展到其他章节",
                  "命令、对话、要求",
                  "所有例外",
                  "引文只能证明",
                  "计划、想象、假设或条件句",
                  "结果只供作者阅读")),
              [s for s in ("不要扩展到其他章节", "命令、对话、要求", "所有例外",
                           "引文只能证明", "计划、想象、假设或条件句",
                           "结果只供作者阅读") if s not in prompt])
        check("勾选规则全文进提示词（含例外 / 强制方式 / 优先级）",
              all(s in prompt for s in (sel_texts["rule"], sel_texts["rule_ex"],
                                        "scope_type", "enforcement", "rule_order",
                                        "货币已废除")), prompt[:300])
        check("未勾选规则不进提示词",
              all(s not in prompt for s in (sel_texts["rule_other"],
                                            sel_texts["rule_config"], "rule:r-night",
                                            "rule:r-config")))
        check("只放勾选的规则/记录编号",
              "rule:r-global" in prompt and ids["own_i001"] in prompt
              and ids["rel_c001_c002"] in prompt and ids["mental_c001"] in prompt)
        check("未勾选的状态记录不进提示词",
              all(x not in prompt for x in (
                  ids["mental_c002"], ids["rel_c002_c003"], ids["own_i002"],
                  ids["own_ch2"])))
        check("提示词带未勾选类别不检查的边界",
              "未列在上面的规则、记录和章节本次不检查" in prompt)
        check("三条状态资料只放作者勾选的记录编号",
              plan["selection"]["item_ownership"] == [ids["own_i001"]]
              and plan["selection"]["relationship_state"] == [ids["rel_c001_c002"]]
              and plan["selection"]["mental_state"] == [ids["mental_c001"]])

        print("\n[2] 假模型：错误引文 / 错误位置 / 未勾选来源被丢弃并计数")
        # 让正文在后面改掉：用 rev1 固定版本检查时仍应按旧版校验
        changed_text2 = "第二章\n新版本正文，旧钥匙已经不在。\n"
        (tmp / "data/chapters/raw/02.md").write_text(changed_text2, encoding="utf-8")
        before_tree = _tree_hash(tmp)
        good = _good_response(text2, q2, ids)
        fake = FakeClient(json.dumps(good, ensure_ascii=False))
        ok, msg, payload = C.run_check(
            tmp, chapter=2, revision_id=rev1, selection=sel, client=fake)
        check("检查成功（损坏引文的疑点不会让整次检查失败）", ok, msg)
        if not ok:
            return 1
        check("模型只调用一次，并且拿到固定版本提示词",
              len(fake.calls) == 1
              and any("本章正文开始" in str(m.get("content") or "")
                      for m in fake.calls[0]["messages"]))
        check("结果 revision 锁定 rev1（不是改后的当前正文）",
              payload["revision"]["revision_id"] == rev1
              and payload["revision"]["content_hash"] == hash1
              and payload["revision"]["content_hash"] != EA.sha256_text(changed_text2),
              payload.get("revision"))
        fw = payload["findings"]
        check("四类 findings 均保留有效疑点（各 1 条）",
              {k: len(fw[k]) for k in C.CHECK_TYPES}
              == {"world_rules": 1, "item_ownership": 1,
                  "relationship_state": 1, "mental_state": 1}, fw)
        valid = fw["world_rules"][0]
        check("有效疑点带说明 / 来源 / 逐字引文 / 位置 / 六项锚点",
              valid.get("message") == "配给制下出现货币交易"
              and valid.get("source_ids") == ["rule:r-global"]
              and valid.get("quote") == q2["a"]
              and valid.get("start") == _q(text2, q2["a"])
              and set(EA.ANCHOR_FIELDS) <= set(valid.get("anchor") or {}), valid)
        check("错误引文已被丢弃：只剩 1 条世界规则疑点",
              all(f.get("quote") != "这句话不在正文里" for f in fw["world_rules"]))
        stats = payload["stats"]
        check("丢弃计数：4 条（invalid_source 2 / quote_mismatch 1 / position_mismatch 1）",
              stats["findings"] == 4 and stats["discarded"] == 4
              and stats["discarded_by_reason"] == {
                  "invalid_source": 2, "quote_mismatch": 1, "position_mismatch": 1},
              stats)
        check("按类别计数正确", stats["by_category"] == {
            "world_rules": 1, "item_ownership": 1,
            "relationship_state": 1, "mental_state": 1}, stats["by_category"])
        sug = payload.get("mental_state_suggestion")
        check("心理状态建议最多一条且引文/锚点有效",
              isinstance(sug, dict) and sug.get("character_id") == "character:c001"
              and sug.get("state") == "疑虑" and sug.get("quote") == q2["a"]
              and (sug.get("anchor") or {}).get("revision_id") == rev1, sug)
        check("其他三类没有建议字段", all(k not in payload for k in
              ("world_rules_suggestion", "item_ownership_suggestion",
               "relationship_state_suggestion")))
        check("检查不改任何文件（整棵目录字节不变）",
              _tree_hash(tmp) == before_tree)
        check("计量字段如实带回（token/model/金额）",
              payload.get("usage") == {"prompt_tokens": 1200, "completion_tokens": 320}
              and payload.get("model") == "fake-checker"
              and "cost_yuan" in payload, payload.get("usage"))
        check("未勾选的状态记录仍出现在原正文里但不在提示词（结果只按固定版）",
              ids["own_ch2"] not in prompt)

        print("\n[3] 资料范围 / 固定版本 / 空选择拒绝")
        e = _err(lambda: C.build_request(tmp, chapter=2, selection={}))
        check("空选择不调模型", e and "没有勾选" in e, e)
        e = _err(lambda: C.build_request(tmp, chapter=2,
                                         selection={"rules": ["rule:no-such"]}))
        check("未知规则编号拒绝", e and "没有这条世界规则" in e, e)
        e = _err(lambda: C.build_request(
            tmp, chapter=2, selection={"item_ownership": [ids["rel_c001_c002"]]}))
        check("状态变化类别不对拒绝", e and "没有这条物品归属资料" in e, e)
        e = _err(lambda: C.build_request(
            tmp, chapter=1, revision_id=rev1, selection=sel))
        check("revision_id 与章号不符拒绝", e and "属于第 2 章" in e, e)
        e = _err(lambda: C.build_request(
            tmp, chapter=2, revision_id="rev-nope", selection=sel))
        check("不存在的固定版本拒绝", e and "固定章节版本不存在" in e, e)
        opts = C.list_options(tmp, 2)
        check("可选资料：规则全字段 + 未作废状态变化（不按章号硬过滤）",
              opts["chapter_exists"] is True
              and len(opts["options"]["world_rules"]) == 3
              and ids["own_i001"] in {x["id"] for x in opts["options"]["item_ownership"]}
              and ids["own_ch2"] in {x["id"] for x in opts["options"]["item_ownership"]}
              and ids["rel_c001_c002"] in {x["id"] for x in opts["options"]["relationship_state"]}
              and ids["mental_c001"] in {x["id"] for x in opts["options"]["mental_state"]},
              opts.get("options"))
        opts1 = C.list_options(tmp, 1)
        check("换个章号只是标记当前章，可选资料相同",
              opts1["chapter"] == 1
              and len(opts1["options"]["world_rules"]) == 3
              and {x["id"] for x in opts1["options"]["item_ownership"]}
              == {x["id"] for x in opts["options"]["item_ownership"]},
              opts1.get("options"))

        print("\n[4] 作废记录不再可选；截断 / 非 JSON 失败")
        okv, _v = CR.void_record(tmp, ids["mental_c002"], "夹具：作废", confirmed=True)
        check("夹具：作废一条往章心理记录", okv)
        opts_after = C.list_options(tmp, 2)
        check("作废记录不在可选心理状态里",
              ids["mental_c002"] not in
              {x["id"] for x in opts_after["options"]["mental_state"]}
              and ids["mental_c001"] in
              {x["id"] for x in opts_after["options"]["mental_state"]},
              opts_after["options"]["mental_state"])
        e = _err(lambda: C.build_request(
            tmp, chapter=2, selection={"mental_state": [ids["mental_c002"]]}))
        check("选作废记录 / 无其它选择时拒绝", e and "没有这条人物心理状态资料" in e, e)
        ok_len, msg_len, pay_len = C.run_check(
            tmp, chapter=2, revision_id=rev1, selection=sel,
            client=FakeClient("{}", finish="length"))
        check("模型输出被截断 → 失败，不给半截结果",
              (not ok_len) and "截断" in msg_len and pay_len is None, msg_len)
        ok_bad, msg_bad, pay_bad = C.run_check(
            tmp, chapter=2, revision_id=rev1, selection=sel,
            client=FakeClient("这不是 JSON"))
        check("模型不按 JSON 返回 → 失败",
              (not ok_bad) and "JSON" in msg_bad and pay_bad is None, msg_bad)
        good_multi = _good_response(text2, q2, ids)
        sug = good_multi["mental_state_suggestion"]
        good_multi["mental_state_suggestion"] = [sug, dict(sug, state="第二条建议")]
        ok_m, msg_m, pay_m = C.run_check(
            tmp, chapter=2, revision_id=rev1, selection=sel,
            client=FakeClient(json.dumps(good_multi, ensure_ascii=False)))
        check("多条心理状态建议只保留第一条，多余一条计数丢弃",
              ok_m and (pay_m.get("mental_state_suggestion") or {}).get("state") == "疑虑"
              and (pay_m.get("stats", {}).get("discarded_by_reason") or {}).get(
                  "too_many_suggestions") == 1,
              (msg_m, (pay_m or {}).get("stats")))

        print("\n[5] 规则全文上限：超 60000 字符整批拒、不截断例外")
        tmp2 = Path(tempfile.mkdtemp(prefix="nf_chapter_check_big_"))
        for d in ("data/setting", "data/chapters/raw"):
            (tmp2 / d).mkdir(parents=True, exist_ok=True)
        (tmp2 / "data/setting/setting.json").write_text(json.dumps({
            "characters": [],
            "world": {"rules": [{
                "id": "r-big", "name": "超长规则", "statement": "规" * 60050,
                "exceptions": [{"condition": "条件", "effect": "效果"}]}]},
        }, ensure_ascii=False), encoding="utf-8")
        (tmp2 / "data/chapters/raw/01.md").write_text("第一章\n正文。\n", encoding="utf-8")
        e = _err(lambda: C.build_request(
            tmp2, chapter=1, selection={"world_rules": ["rule:r-big"]}))
        check("超 60000 字符拒绝且说明不截断",
              e and "超过上限" in e and "不截断" in e, e)
        opts_big = C.list_rules(tmp2)
        check("超长规则在 list_rules 里保持完整字段",
              opts_big and len(opts_big["rules"][0]["statement"]) == 60050)

        print("\n[6] CLI 冒烟（--options / --show-prompt 零 token）")
        cli = [sys.executable, str(ROOT / "scripts" / "chapter_check.py")]
        r1 = subprocess.run(cli + ["--options", "--chapter", "2", "--root", str(tmp),
                                   "--json"],
                            capture_output=True, text=True, encoding="utf-8", timeout=60)
        check("CLI --options 输出可选资料",
              r1.returncode == 0 and '"world_rules"' in (r1.stdout or "")
              and '"配给制"' in (r1.stdout or ""), (r1.returncode, r1.stderr[:200]))
        r2 = subprocess.run(cli + [
            "--chapter", "2", "--root", str(tmp), "--revision", rev1,
            "--rules", "rule:r-global", "--items", ids["own_i001"],
            "--relationships", ids["rel_c001_c002"], "--mental", ids["mental_c001"],
            "--show-prompt", "--json"],
            capture_output=True, text=True, encoding="utf-8", timeout=60)
        out2 = r2.stdout or ""
        check("CLI --show-prompt 只造提示词、含勾选资料、不含未勾选规则",
              r2.returncode == 0 and "配给制" in out2 and "夜间宵禁" not in out2
              and "机器人执行" not in out2, (r2.returncode, r2.stderr[:200]))

        print("\n[7] 规则源优先级：已确认规则卡 → 章后检查；没有确认卡才回落旧源")
        from utils import world_rule_cards as WRC
        tmp3 = Path(tempfile.mkdtemp(prefix="nf_chapter_check_cards_"))
        try:
            for d in ("data/setting", "data/chapters/raw", "data/state", "config"):
                (tmp3 / d).mkdir(parents=True, exist_ok=True)
            (tmp3 / "data/setting/setting.json").write_text(json.dumps({
                "characters": [{"id": "c001", "name": "岑渡", "role": "引航员"}],
                "world": {"rules": [{
                    "id": "r-legacy", "name": "旧规则甲",
                    "statement": "旧规则甲的正文。",
                    "exceptions": ["战时紧急：可临时以物易物"],
                    "scope_type": "global", "enforcement": "旧强制",
                    "rule_order": 1}]},
            }, ensure_ascii=False), encoding="utf-8")
            (tmp3 / "config/world_rules.yaml").write_text(
                "rules:\n  - name: 旧规则乙\n    statement: 旧规则乙的正文。\n",
                encoding="utf-8")
            (tmp3 / "data/chapters/raw/01.md").write_text(
                "第一章\n岑渡在灰闸口点灯。\n", encoding="utf-8")
            okd, draft = WRC.draft_from_sources(tmp3, confirmed=True)
            check("夹具：从旧源生成两张待确认规则草稿", okd and draft.get("created") == 2, draft)
            by_name = {c["name"]: c["id"] for c in draft.get("cards") or []}
            okc, _ = WRC.confirm_card(tmp3, by_name["旧规则甲"], confirmed=True)
            check("夹具：确认其中一张规则卡", okc)
            listed = C.list_rules(tmp3)
            names = [x["name"] for x in listed["rules"]]
            card = listed["rules"][0] if listed["rules"] else {}
            check("有确认卡时只列已确认卡（旧源与待确认卡都不列）",
                  listed.get("source") == "rule_cards"
                  and names == ["旧规则甲"]
                  and any(str(x.get("id", "")).startswith("rule:wr-") for x in listed["rules"]),
                  listed)
            check("已确认卡保留完整字段（例外/适用范围/强制方式/优先级）",
                  card.get("exceptions") == [{"condition": "战时紧急",
                                              "effect": "可临时以物易物"}]
                  and card.get("scope_type") == "global"
                  and card.get("enforcement") == "旧强制"
                  and card.get("rule_order") == 1, card)
            check("规则卡不把内部字段（status/source/notes/时间戳）塞进资料",
                  all(k not in card for k in ("status", "notes", "created_at",
                                              "confirmed_at")),
                  sorted(card))
            opts3 = C.list_options(tmp3, 1)
            check("list_options 标出规则源为 rule_cards 且只列该卡",
                  opts3.get("rules_source") == "rule_cards"
                  and [x["name"] for x in opts3["options"]["world_rules"]] == ["旧规则甲"]
                  and opts3.get("warnings") == [], opts3)
            card_id = card.get("id")
            plan3 = C.build_request(tmp3, chapter=1,
                                    selection={"world_rules": [card_id]})
            prompt3 = "\n".join(str(m.get("content") or "")
                                for m in plan3.get("messages") or [])
            check("勾选确认卡 → 提示词带它的正文/例外/适用范围/优先级",
                  "旧规则甲的正文" in prompt3 and "战时紧急" in prompt3
                  and "scope_type" in prompt3 and "rule_order" in prompt3
                  and "旧规则乙" not in prompt3, prompt3[:400])
            e = _err(lambda: C.build_request(
                tmp3, chapter=1, selection={"world_rules": ["rule:r-legacy"]}))
            check("有确认卡时旧规则编号不再可选（不会两套来源打架）",
                  e and "没有这条世界规则" in e, e)

            print("\n[8] 没有确认卡 / 卡文件坏 → 回落旧规则源（并说明原因）")
            tmp4 = Path(tempfile.mkdtemp(prefix="nf_chapter_check_legacy_"))
            try:
                for d in ("data/setting", "data/chapters/raw", "data/state", "config"):
                    (tmp4 / d).mkdir(parents=True, exist_ok=True)
                (tmp4 / "data/setting/setting.json").write_text(json.dumps({
                    "characters": [],
                    "world": {"rules": [{"id": "r-legacy", "name": "旧规则甲",
                                         "statement": "旧规则甲的正文。"}]},
                }, ensure_ascii=False), encoding="utf-8")
                (tmp4 / "data/chapters/raw/01.md").write_text(
                    "第一章\n正文。\n", encoding="utf-8")
                okd4, draft4 = WRC.draft_from_sources(tmp4, confirmed=True)
                check("夹具：只有待确认卡（没有已确认卡）", okd4 and draft4.get("created") == 1)
                listed4 = C.list_rules(tmp4)
                check("没有确认卡 → 回落旧源，待确认卡不列出",
                      listed4.get("source") == "legacy"
                      and [x["name"] for x in listed4["rules"]] == ["旧规则甲"]
                      and listed4.get("errors") == [], listed4)
                (tmp4 / "data/state/world_rule_cards.json").write_text(
                    "这不是 JSON", encoding="utf-8")
                listed5 = C.list_rules(tmp4)
                check("规则卡文件读不出来 → 回落旧源并在 errors 说明",
                      listed5.get("source") == "legacy"
                      and [x["name"] for x in listed5["rules"]] == ["旧规则甲"]
                      and any("世界规则卡读不出来" in e
                              for e in listed5.get("errors") or []), listed5)
            finally:
                shutil.rmtree(tmp4, ignore_errors=True)
        finally:
            shutil.rmtree(tmp3, ignore_errors=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        if tmp2:
            shutil.rmtree(tmp2, ignore_errors=True)
        # _fixture 的根若与 tmp 不同（这里 tmp 已指到它），清理保证干净
        try:
            shutil.rmtree(tmp, ignore_errors=True)
        except Exception:                                    # noqa: BLE001
            pass

    print("\n" + "=" * 60)
    print("  通过 %d / 失败 %d" % (len(PASS), len(FAIL)))
    for f in FAIL:
        print("    -", f)
    print("=" * 60)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
