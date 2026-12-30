# -*- coding: utf-8 -*-
"""写前裁定卡 + 事实台账（P0-1 第一刀，2026-12-29）。

锁：
1. 未配置（无 facts.json / cards/）→ active=False、不拦旧工作区；
2. 启用后缺台账 / 缺章卡 / 坏 JSON / 缺 time_anchor → 不通过；
3. 同 (主体,属性) 两个有效值 → 冲突；cognition / superseded 不算冲突；
4. 本章 key_values 与台账对账；枪长 >2.6m / 步幅 >2m → 物理量越界；
5. inherit: true 可继承上一章字段，但 time_anchor 不继承；
6. stage4 启用后缺卡 → 拒发写作任务（模型调用次数 = 0）。

用法：python tests/unit/test_fact_ledger.py
"""
import io
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from utils import fact_ledger as fl                    # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  -> " + str(detail)[:240]) if detail else ""))


def _json(p, obj):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


def make_root(facts=None, card=None, card_no=1, total=2):
    tmp = Path(tempfile.mkdtemp(prefix="nf_fact_ledger_"))
    (tmp / "config").mkdir()
    (tmp / "config" / "project.yaml").write_text(
        "book:\n  name: 测试书\n  chapters: %d\n" % total, encoding="utf-8")
    if facts is not None:
        _json(tmp / "data" / "canon" / "facts.json", facts)
    if card is not None:
        _json(tmp / "data" / "canon" / "cards" / ("%02d.json" % card_no), card)
    return tmp


def _facts(*items, cog=None):
    return {"version": 1, "facts": list(items), "cognition": list(cog or [])}


def _card(**kw):
    base = {"chapter": 1, "time_anchor": "2025-11",
            "location": "旧城档案馆", "present": ["主角"],
            "knowledge": {}, "props": {"主角": ["长枪"]}, "key_values": [],
            "goals": ["接任务"], "locked_quotes": []}
    base.update(kw)
    return base


def case_inactive():
    print("\n[1] 未配置：不拦旧工作区，明说未生效")
    tmp = make_root()
    try:
        check("active=False", fl.active(tmp) is False)
        r = fl.check(tmp, 1)
        check("check active=False / ok=True", r["active"] is False and r["ok"] is True, r)
        check("summary 明说未生效（不是通过）",
              "未生效（不是通过）" in fl.summary(r), fl.summary(r))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def case_missing_shapes():
    print("\n[2] 启用后缺台账 / 缺卡 / 坏数据都不过")
    tmp = make_root(facts=_facts())
    try:
        r = fl.check(tmp, 1)
        check("有台账没章卡 → 不通过且点名缺卡",
              r["ok"] is False and any(i["code"] == "no_chapter_card"
                                        for i in r["issues"]), r["issues"])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    tmp = make_root(card=_card())
    try:
        r = fl.check(tmp, 1)
        check("只有卡没台账 → 点名缺 facts.json",
              r["ok"] is False and any(i["code"] == "no_fact_ledger"
                                        for i in r["issues"]), r["issues"])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    tmp = make_root(facts=_facts(), card=_card(time_anchor=""))
    try:
        r = fl.check(tmp, 1)
        check("time_anchor 空 → no_time_anchor",
              r["ok"] is False and any(i["code"] == "no_time_anchor"
                                        for i in r["issues"]), r["issues"])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    tmp = make_root(facts=_facts(), card=_card())
    try:
        (tmp / "data" / "canon" / "facts.json").write_text("{bad json", encoding="utf-8")
        r = fl.check(tmp, 1)
        check("坏 facts.json → 不通过且说清读不出",
              r["ok"] is False and any(i["code"] == "bad_fact_ledger"
                                        for i in r["issues"]), r["issues"])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def case_conflict_and_cognition():
    print("\n[3] 同属性多值冲突：事实要裁，认知不拦")
    facts = _facts(
        {"subject": "主角", "attribute": "称谓", "value": "他",
         "source": "已发表正文", "state": "settled"},
        {"subject": "主角", "attribute": "称谓", "value": "她",
         "source": "作者", "state": "open"},
        cog=[{"subject": "主角", "attribute": "称谓", "value": "它",
              "who": "主角", "source": "第2章", "state": "cognition"}],
    )
    tmp = make_root(facts=facts, card=_card())
    try:
        r = fl.check(tmp, 1)
        check("同 (主体,属性) 两个有效值 → fact_conflict",
              r["ok"] is False and any(i["code"] == "fact_conflict"
                                        for i in r["issues"]), r["issues"])
        check("cognition 里的不同值不算冲突",
              not any("它" in (i.get("values") or []) for i in r["issues"]))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    # 把不同值标 superseded → 不冲突
    facts2 = _facts(
        {"subject": "主角", "attribute": "称谓", "value": "他",
         "source": "已发表正文", "state": "settled"},
        {"subject": "主角", "attribute": "称谓", "value": "她",
         "source": "旧稿", "state": "superseded"},
        {"subject": "主角", "attribute": "称谓", "value": "它",
         "source": "人物说错", "state": "cognition"},
    )
    tmp = make_root(facts=facts2, card=_card())
    try:
        r = fl.check(tmp, 1)
        check("superseded / cognition 留下不冲突",
              r["ok"] is True, r["issues"])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    # 本章 key_values 与台账对账
    facts3 = _facts(
        {"subject": "主角", "attribute": "枪长", "value": "2米",
         "source": "作者", "state": "settled"},
    )
    tmp = make_root(
        facts=facts3,
        card=_card(key_values=[{"subject": "主角", "attribute": "枪长", "value": "4米"}]),
    )
    try:
        r = fl.check(tmp, 1)
        codes = [i["code"] for i in r["issues"]]
        check("卡与台账同属性不同值 → fact_conflict + physical",
              "fact_conflict" in codes and "physical_out_of_range" in codes, r["issues"])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def case_physical():
    print("\n[4] 物理量上限：枪长 >2.6m / 步幅 >2m")
    facts = _facts()
    tmp = make_root(facts=facts, card=_card(key_values=[
        {"attribute": "枪长", "value": "4米"},   # 超 2.6m
        {"attribute": "步幅", "value": "200厘米"},  # 2m 恰好不超
    ]))
    try:
        r = fl.check(tmp, 1)
        check("4米枪长 → physical_out_of_range",
              any(i["code"] == "physical_out_of_range" and "枪长" in i.get("detail", "")
                  for i in r["issues"]), r["issues"])
        check("200厘米步幅（=2m）不超线",
              not any("步幅" in i.get("detail", "") for i in r["issues"]), r["issues"])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    tmp = make_root(facts=facts, card=_card(key_values=[
        {"attribute": "长枪长度", "value": "2.7m"},
        {"attribute": "步幅", "value": "2.1m"},
    ]))
    try:
        r = fl.check(tmp, 1)
        notes = [i.get("detail", "") for i in r["issues"]]
        check("别名与真实数值都能判（长枪 2.7m / 步幅 2.1m）",
              any("枪长" in x for x in notes) and any("步幅" in x for x in notes), notes)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def case_inherit():
    print("\n[5] 继承：可继承字段沿用，time_anchor 不继承")
    facts = _facts()
    tmp = make_root(facts=facts, card=_card(), card_no=1)
    try:
        c2 = _card(**{"chapter": 2, "time_anchor": "2026-01", "inherit": True,
                      "location": "", "present": [], "props": {}, "goals": []})
        _json(tmp / "data" / "canon" / "cards" / "02.json", c2)
        res = fl.load_card(tmp, 2)
        card = res["card"]
        check("location 从上一章继承", card.get("location") == "旧城档案馆", card.get("location"))
        check("props/goals 继承", card.get("props") and card.get("goals"), res.get("inherited"))
        check("time_anchor 保持本章自己的", card.get("time_anchor") == "2026-01",
              card.get("time_anchor"))
        check("报告继承了哪些字段", "location" in (res.get("inherited") or []), res.get("inherited"))
        # 本章没写时间锚、继承 true：绝不能从上一章借来
        c3 = _card(**{"chapter": 2, "time_anchor": "", "inherit": True})
        _json(tmp / "data" / "canon" / "cards" / "02.json", c3)
        r = fl.check(tmp, 2)
        check("time_anchor 为空仍被拦（不借上一章）",
              any(i["code"] == "no_time_anchor" for i in r["issues"]), r["issues"])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


class CountingClient:
    """stage4 假 client：只数调用，不调模型。"""

    def __init__(self):
        self.calls = 0

    def write_task(self, task_dir, name, content):
        self.calls += 1
        p = Path(task_dir) / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
        return str(p)

    def run_task(self, task_path, **kwargs):
        self.calls += 1
        return {"exit_code": 1, "tokens": 10, "text": "", "model": "fake"}


def case_stage4_refuses():
    print("\n[6] stage4 启用后缺卡 → 拒发写作任务（模型调用次数 = 0）")
    import yaml
    import stage4_writing as s4
    from utils.progress_manager import ProgressManager
    tmp = make_root(facts=_facts(), card=None, total=1)
    origin = os.getcwd()
    try:
        (tmp / "config" / "system.yaml").write_text(
            (ROOT / "config" / "system.yaml").read_text(encoding="utf-8"),
            encoding="utf-8")
        (tmp / "data" / "state").mkdir(parents=True, exist_ok=True)
        (tmp / "data" / "chapters" / "raw").mkdir(parents=True, exist_ok=True)
        os.chdir(tmp)
        cfg = yaml.safe_load((tmp / "config" / "system.yaml").read_text(encoding="utf-8"))
        proj = yaml.safe_load((tmp / "config" / "project.yaml").read_text(encoding="utf-8"))
        progress = ProgressManager(str(tmp / "data" / "state" / "progress.json"))
        c = CountingClient()
        ok, msg = s4.run_stage(cfg, proj, progress, None, None, client=c,
                               task_dir=str(tmp / "data" / "state" / "tasks"))
        failed = progress.failed_chapters(4)
        check("阶段判失败", ok is False, msg)
        check("模型调用次数 = 0（闸在发请求之前）", c.calls == 0, "calls=%d" % c.calls)
        check("失败原因点名写前闸/缺卡",
              bool(failed) and "写前闸" in str(failed[0].get("error") or ""),
              failed[:1] or msg)
    finally:
        os.chdir(origin)
        shutil.rmtree(tmp, ignore_errors=True)


def case_save_roundtrip():
    print("\n[7] 界面写口：保存 / 校验 / 备份 / 只传部分不清空")
    tmp = make_root(facts=None, card=None, total=2)
    try:
        ok, msg, saved = fl.save_ledger(tmp, facts=[
            {"subject": "主角", "attribute": "枪长", "value": "2米",
             "source": "正文", "state": "settled"},
            {"subject": "主角", "attribute": "称谓", "value": "他",
             "source": "正文", "state": "settled"},
        ], cognition=[{
            "subject": "主角", "attribute": "随身器物来源",
            "value": "他记错了", "who": "主角", "source": "第3章",
        }])
        check("S1 保存事实台账成功", ok is True, msg)
        check("S1 写进 facts.json 且 version=1",
              (tmp / "data" / "canon" / "facts.json").is_file()
              and saved.get("version") == 1)
        led = fl.load_ledger(tmp)
        check("S1 回读 2 条事实 + 1 条认知",
              len(led.get("facts") or []) == 2
              and len(led.get("cognition") or []) == 1, led)
        check("S1 认知保留 who / state=cognition",
              led["cognition"][0].get("who") == "主角"
              and led["cognition"][0].get("state") == "cognition",
              led["cognition"])
        bad_ok, bad_msg, _ = fl.save_ledger(
            tmp, facts=[{"subject": "", "attribute": "签名", "value": "x",
                         "source": "", "state": "open"}], cognition=[])
        check("S2 坏行拒收（带行号）", bad_ok is False and "facts[1]" in bad_msg, bad_msg)
        check("S2 拒收时旧数据不变", len(fl.load_ledger(tmp).get("facts") or []) == 2)
        ok_m, msg_m, _ = fl.save_ledger(
            tmp, facts=[{"subject": "主角", "attribute": "习惯",
                         "value": "沉默", "source": "正文", "state": "settled"}],
            cognition=[])
        check("S2b 再保存一次成功", ok_m is True, msg_m)
        hist = list(fl.history_dir(tmp).glob("facts_*.json"))
        check("S3 覆盖写前备份旧版（facts_*.json 至少 1 份）", len(hist) >= 1,
              [p.name for p in hist])
        ok2, msg2, _card = fl.save_card(tmp, 2, {
            "time_anchor": "2026-05", "location": "旧城档案馆",
            "present": ["主角", "师姐"], "knowledge": {"主角": ["任务文书"]},
            "props": {"主角": ["长枪"]},
            "key_values": [{"subject": "主角", "attribute": "枪长", "value": "2米"}],
            "goals": ["接任务"], "locked_quotes": ["踩镲"], "inherit": False,
        })
        check("S4 保存裁定卡成功", ok2 is True, msg2)
        card_disk = json.loads(
            (tmp / "data" / "canon" / "cards" / "02.json").read_text(encoding="utf-8"))
        check("S4 落盘字段齐",
              card_disk.get("time_anchor") == "2026-05"
              and card_disk.get("present") == ["主角", "师姐"]
              and card_disk.get("knowledge") == {"主角": ["任务文书"]}
              and card_disk.get("locked_quotes") == ["踩镲"], card_disk)
        ok3, msg3, _ = fl.save_card(tmp, 2, {"time_anchor": ""})
        check("S5 缺时间锚拒收", ok3 is False and "time_anchor" in msg3, msg3)
        ok4, msg4, _ = fl.save_card(tmp, 2, {"location": "新地点"})
        raw4 = fl.load_card(tmp, 2, inherit=False).get("card") or {}
        check("S6 只传部分字段 → 其余保留（不清空）",
              ok4 is True and raw4.get("present") == ["主角", "师姐"]
              and raw4.get("location") == "新地点", msg4)
        check("S6 覆盖写前旧卡备份（02_*.json）",
              bool(list(fl.history_dir(tmp).glob("02_*.json"))))
        r = fl.check(tmp, 2)
        check("S7 保存后写前体检通过（有事实有卡有锚）",
              r.get("active") is True and r.get("ok") is True, r)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    print("=" * 66)
    print("写前裁定卡 + 事实台账（P0-1 第一刀）")
    print("=" * 66)
    for fn in (case_inactive, case_missing_shapes, case_conflict_and_cognition,
               case_physical, case_inherit, case_stage4_refuses,
               case_save_roundtrip):
        fn()
    print("-" * 66)
    print("通过 %d / 失败 %d" % (len(PASS), len(FAIL)))
    if FAIL:
        print("未通过：" + "、".join(FAIL))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
