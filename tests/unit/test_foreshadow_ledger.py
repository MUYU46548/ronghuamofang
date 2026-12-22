# -*- coding: utf-8 -*-
"""伏笔账本（12-13 报告卡 2）回归（2026-12-22）。

钉住：
1. 新建记录初始已计划；标题/正文/位置上限与位置范围校验；
2. 状态切换只允许固定路线，非法切换拒绝；进已埋设/已收回前证据必须齐；
3. 埋设/收回证据必须能回当前章逐字找到；锚点写入后不可替换；
4. 正文改动后旧记录原样保留，只标 needs_review；读账本不写盘；
5. 作废必须写原因，不改原引文/锚点；
6. 超期清单只列“已埋设 + 回收范围已标记写完 + 没有有效收回证据”的记录；
7. 全程不调用模型。

用法：python tests/unit/test_foreshadow_ledger.py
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

from utils import evidence_anchor as EA                            # noqa: E402
from utils import foreshadow_ledger as FL                          # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                          ("  -> " + str(detail)[:240]) if (detail and not cond) else ""))


def _ledger_bytes(tmp):
    return (tmp / FL.LEDGER_REL).read_bytes()


def _add_planted(tmp, rid, chapter=1, quote="甲把旧钥匙埋进井口"):
    return FL.set_evidence(tmp, rid, "planted", chapter, quote)


def main():
    tmp = Path(tempfile.mkdtemp(prefix="nf_fs_ledger_"))
    text1 = "开头😀。\n船头的灯五年只灭过两次。\n甲把旧钥匙埋进井口。\n"
    quote1 = "船头的灯五年只灭过两次"
    try:
        for d in ("data/chapters/raw", "data/state"):
            (tmp / d).mkdir(parents=True, exist_ok=True)
        (tmp / "data/chapters/raw/01.md").write_text(text1, encoding="utf-8")
        (tmp / "data/chapters/raw/02.md").write_text(
            "第2章开头。\n雾里有人喊出灯的名字。\n钥匙重见天日。\n", encoding="utf-8")

        print("\n[1] 新建记录与字段校验")
        ok, rec = FL.create_record(
            tmp, record_id="fl-main", title="船头的灯", content="一盏灯五年只灭过两次。",
            target_effect="让读者记住这盏灯", planting_position={"scope": "volume", "id": 1},
            resolution_position="场景:vol1-p1-s2")
        check("新建成功且初始 status=planned", ok and rec.get("status") == "planned", rec)
        check("记录 version=1 / 证据为空 / 派生标记为空",
              rec.get("version") == 1 and rec.get("planted_evidence") is None
              and rec.get("resolved_evidence") is None
              and rec.get("planted_needs_review") is False
              and rec.get("resolved_needs_review") is False
              and rec.get("overdue") is False, rec)
        check("位置对象归一化为 {scope,id}",
              rec.get("planting_position") == {"scope": "volume", "id": "1"}
              and rec.get("resolution_position") == {"scope": "scene", "id": "vol1-p1-s2"},
              rec)
        data = json.loads((tmp / FL.LEDGER_REL).read_text(encoding="utf-8"))
        check("数据格式显式写入 schema / written_scopes / records",
              data.get("schema") == 1 and data.get("written_scopes") == []
              and len(data.get("records") or []) == 1, data)

        ok, r2 = FL.create_record(
            tmp, title="旧钥匙", content="井口的旧钥匙还带着泥。",
            planting_position={"scope": "part", "id": "vol1-p1"},
            resolution_position={"scope": "volume", "id": "2"})
        check("不传编号自动生成，且不覆盖已有编号", ok and r2.get("id") == "fl-0001",
              r2.get("id") if isinstance(r2, dict) else r2)

        before = _ledger_bytes(tmp)
        ok, msg = FL.create_record(tmp, record_id="fl-main", title="重复", content="重复",
                                   planting_position="卷:1", resolution_position="卷:1")
        check("重复编号拒绝", (not ok) and "已存在" in str(msg), msg)
        ok, msg = FL.create_record(tmp, title="  ", content="内容",
                                   planting_position="卷:1", resolution_position="卷:1")
        check("空标题拒绝", (not ok) and "标题" in str(msg), msg)
        ok, msg = FL.create_record(tmp, title="标" * 121, content="内容",
                                   planting_position="卷:1", resolution_position="卷:1")
        check("标题超过 120 字拒绝", (not ok) and "120" in str(msg), msg)
        check("拒绝路径不写盘（重复编号 / 空标题 / 标题过长）",
              _ledger_bytes(tmp) == before)
        ok, msg = FL.create_record(tmp, title="标" * 120, content="内容",
                                   record_id="fl-title120", planting_position="卷:1",
                                   resolution_position="卷:1")
        check("标题恰 120 字接受", ok, msg)
        before = _ledger_bytes(tmp)
        ok, msg = FL.create_record(tmp, title="内容测试", content="字" * 12001,
                                   planting_position="卷:1", resolution_position="卷:1")
        check("内容超过 12000 字拒绝", (not ok) and "12000" in str(msg), msg)
        ok, msg = FL.create_record(tmp, title="位置测试", content="内容",
                                   planting_position={"scope": "chapter", "id": "1"},
                                   resolution_position="卷:1")
        check("位置范围只能是 volume/part/scene", (not ok) and "范围" in str(msg), msg)
        check("拒绝路径不写盘（内容超限 / 范围非法）", _ledger_bytes(tmp) == before)
        check("没有改/删记录内容的入口",
              not hasattr(FL, "update_record") and not hasattr(FL, "delete_record")
              and not hasattr(FL, "edit_record"))

        print("\n[2] 非法状态切换 / 证据前置")
        before = _ledger_bytes(tmp)
        ok, msg = FL.set_status(tmp, "fl-main", "resolved")
        check("已计划 -> 已收回 拒绝", (not ok) and "不允许" in str(msg), msg)
        ok, msg = FL.set_status(tmp, "fl-main", "planted")
        check("无埋设证据 -> 已埋设 拒绝", (not ok) and "埋设证据" in str(msg), msg)
        check("拒绝的状态切换不写盘", _ledger_bytes(tmp) == before)
        ok, msg = FL.set_status(tmp, "fl-main", "planned")
        check("同状态切换视为未变化（不写盘）", ok and _ledger_bytes(tmp) == before, msg)

        print("\n[3] 埋设证据：逐字锚定 / 不可替换")
        before = _ledger_bytes(tmp)
        ok, msg = FL.set_evidence(tmp, "fl-main", "planted", 1, "根本没有这句话")
        check("找不到引文拒绝", (not ok) and "找不到" in str(msg), msg)
        ok, msg = FL.set_evidence(tmp, "fl-main", "planted", 1, quote1, start=1)
        check("起始位置对不上拒绝", (not ok) and "位置" in str(msg), msg)
        ok, msg = FL.set_evidence(tmp, "fl-main", "planted", 0, quote1)
        check("非法章号拒绝", (not ok) and "章号" in str(msg), msg)
        ok, msg = FL.set_evidence(tmp, "fl-main", "planted", 1, "")
        check("空引文拒绝", (not ok) and "引文" in str(msg), msg)
        check("失败的证据写入不写盘", _ledger_bytes(tmp) == before)
        ok, msg = FL.set_evidence(tmp, "fl-main", "planted", 1, quote1)
        check("埋设证据写入成功", ok, msg)
        rec = FL.get_record(tmp, "fl-main") or {}
        anchor_p = rec.get("planted_evidence") or {}
        check("锚点六项齐", set(EA.ANCHOR_FIELDS) <= set(anchor_p), anchor_p)
        check("emoji 按字符计：start=5 且切片逐字相等",
              anchor_p.get("start") == 5 == text1.find(quote1)
              and text1[5:5 + len(quote1)] == quote1, anchor_p.get("start"))
        check("锚定在版本 ch01 / v1，且状态仍由作者决定（planned）",
              anchor_p.get("chapter_id") == "ch01" and anchor_p.get("version") == 1
              and rec.get("status") == "planned" and rec.get("version") == 2, rec)
        ok, msg = FL.set_evidence(tmp, "fl-main", "planted", 1, "甲把旧钥匙埋进井口")
        check("已锚定再写（换一句也）拒绝", (not ok) and "不可修改" in str(msg), msg)
        rec2 = FL.get_record(tmp, "fl-main") or {}
        check("原锚点/引文未被替换",
              rec2.get("planted_evidence") == anchor_p and rec2.get("version") == 2, rec2)

        print("\n[4] 状态路线 + 收回证据")
        ok, msg = FL.set_status(tmp, "fl-main", "planted")
        check("有埋设证据：已计划 -> 已埋设 成功", ok, msg)
        rec = FL.get_record(tmp, "fl-main") or {}
        check("状态+版本推进", rec.get("status") == "planted" and rec.get("version") == 3, rec)
        ok, msg = FL.set_status(tmp, "fl-main", "resolved")
        check("无收回证据 -> 已收回 拒绝", (not ok) and "收回证据" in str(msg), msg)
        ok, msg = FL.set_evidence(tmp, "fl-main", "resolved", 2, "钥匙重见天日")
        check("收回证据写入成功", ok, msg)
        rec = FL.get_record(tmp, "fl-main") or {}
        anchor_r = rec.get("resolved_evidence") or {}
        check("收回锚点指向第 2 章 v1",
              anchor_r.get("chapter_id") == "ch02" and anchor_r.get("version") == 1
              and anchor_r.get("quote") == "钥匙重见天日", anchor_r)
        ok, msg = FL.set_status(tmp, "fl-main", "resolved")
        check("已埋设 -> 已收回 成功", ok, msg)
        rec = FL.get_record(tmp, "fl-main") or {}
        v_resolved = rec.get("version")
        ok, msg = FL.set_status(tmp, "fl-main", "resolved")
        check("同状态不算切换（版本不涨）",
              ok and rec.get("version") == v_resolved
              and (FL.get_record(tmp, "fl-main") or {}).get("version") == v_resolved, msg)
        ok, msg = FL.set_status(tmp, "fl-main", "planned")
        check("已收回 -> 已计划 拒绝", (not ok) and "不允许" in str(msg), msg)
        ok, msg = FL.set_status(tmp, "fl-main", "planted")
        check("已收回 -> 已埋设 允许", ok, msg)
        ok, msg = FL.set_status(tmp, "fl-main", "resolved")
        check("已埋设 -> 已收回再次允许", ok, msg)

        print("\n[5] 已放弃路线（合法与非法）")
        ok, rec_a = FL.create_record(tmp, record_id="fl-abandon", title="旧钥匙",
                                     content="甲把旧钥匙埋进井口。",
                                     planting_position="卷:1", resolution_position="卷:2")
        check("创建第二条 planned 记录", ok, rec_a)
        ok, msg = FL.set_status(tmp, "fl-abandon", "abandoned")
        check("已计划 -> 已放弃 成功", ok, msg)
        ok, msg = FL.set_status(tmp, "fl-abandon", "resolved")
        check("已放弃 -> 已收回 拒绝", (not ok), msg)
        ok, msg = FL.set_status(tmp, "fl-abandon", "planted")
        check("已放弃 -> 已埋设（无证据）拒绝", (not ok) and "埋设证据" in str(msg), msg)
        ok, msg = _add_planted(tmp, "fl-abandon")
        check("为已放弃记录补埋设证据", ok, msg)
        ok, msg = FL.set_status(tmp, "fl-abandon", "planted")
        check("已放弃 -> 已埋设（有证据）成功", ok, msg)
        ok, msg = FL.set_status(tmp, "fl-abandon", "planned")
        check("已埋设 -> 已计划 允许", ok, msg)

        print("\n[6] 正文变化：旧记录原样，只标待复核；读不写盘")
        ledger_before = _ledger_bytes(tmp)
        data_before = FL.list_ledger(tmp)
        main_before = {r["id"]: r for r in data_before["records"]}["fl-main"]
        check("改正文前 needs_review=False",
              main_before.get("planted_needs_review") is False
              and main_before.get("resolved_needs_review") is False, main_before)
        new_text1 = text1 + "新增😀的一句。\n"
        (tmp / "data/chapters/raw/01.md").write_text(new_text1, encoding="utf-8")
        data_after = FL.list_ledger(tmp)
        main_after = {r["id"]: r for r in data_after["records"]}["fl-main"]
        check("改第 1 章后 planted_needs_review=True",
              main_after.get("planted_needs_review") is True
              and (main_after.get("planted_evidence_review") or {}).get("status")
              == "needs_review", main_after.get("planted_evidence_review"))
        check("收回处（第 2 章未改）仍为 False",
              main_after.get("resolved_needs_review") is False, main_after)
        check("旧锚点/引文原样保留",
              main_after.get("planted_evidence") == anchor_p
              and main_after.get("planted_evidence", {}).get("quote") == quote1, main_after)
        check("读账本不写盘（字节不变）", _ledger_bytes(tmp) == ledger_before)
        (tmp / "data/chapters/raw/02.md").write_text(
            "第2章开头。\n雾里有人喊出灯的名字。\n钥匙重见天日。\n新增一句。\n",
            encoding="utf-8")
        main_both = {r["id"]: r for r in FL.list_ledger(tmp)["records"]}["fl-main"]
        check("改第 2 章后 resolved_needs_review=True",
              main_both.get("resolved_needs_review") is True, main_both)

        print("\n[7] 超期清单：已埋设 + 回收范围已写完 + 没有有效收回证据")
        ok, _r = FL.create_record(
            tmp, record_id="fl-overdue", title="超期伏笔", content="计划在卷 2 收回。",
            planting_position="卷:1", resolution_position="卷:2")
        check("创建超期样本", ok, _r)
        ok, msg = _add_planted(tmp, "fl-overdue")
        check("超期样本埋设证据", ok, msg)
        ok, msg = FL.set_status(tmp, "fl-overdue", "planted")
        check("超期样本 -> 已埋设", ok, msg)

        ok, _r = FL.create_record(
            tmp, record_id="fl-notyet", title="尚未写到范围", content="收回在篇范围。",
            planting_position="卷:1", resolution_position="篇:vol1-p2")
        check("创建未到期样本", ok, _r)
        ok, msg = _add_planted(tmp, "fl-notyet")
        check("未到期样本埋设证据", ok, msg)
        ok, msg = FL.set_status(tmp, "fl-notyet", "planted")
        check("未到期样本 -> 已埋设", ok, msg)

        ok, _r = FL.create_record(
            tmp, record_id="fl-resolved", title="已收回样本", content="有收回证据。",
            planting_position="卷:1", resolution_position="卷:2")
        check("创建已收回样本", ok, _r)
        ok, msg = _add_planted(tmp, "fl-resolved")
        check("已收回样本埋设证据", ok, msg)
        ok, msg = FL.set_status(tmp, "fl-resolved", "planted")
        check("已收回样本 -> 已埋设", ok, msg)
        ok, msg = FL.set_evidence(tmp, "fl-resolved", "resolved", 2, "雾里有人喊出灯的名字")
        check("已收回样本收回证据", ok, msg)
        ok, msg = FL.set_status(tmp, "fl-resolved", "resolved")
        check("已收回样本 -> 已收回", ok, msg)

        ok, _r = FL.create_record(
            tmp, record_id="fl-abandoned", title="已放弃样本", content="不再收回。",
            planting_position="卷:1", resolution_position="卷:2")
        check("创建已放弃样本", ok, _r)
        ok, msg = _add_planted(tmp, "fl-abandoned")
        check("已放弃样本埋设证据", ok, msg)
        ok, msg = FL.set_status(tmp, "fl-abandoned", "planted")
        check("已放弃样本 -> 已埋设", ok, msg)
        ok, msg = FL.set_status(tmp, "fl-abandoned", "abandoned")
        check("已放弃样本 -> 已放弃", ok, msg)

        ok, _r = FL.create_record(
            tmp, record_id="fl-voided", title="收回证据作废", content="作废后重新算超期。",
            planting_position="卷:1", resolution_position="卷:2")
        check("创建收回证据作废样本", ok, _r)
        ok, msg = _add_planted(tmp, "fl-voided")
        check("作废样本埋设证据", ok, msg)
        ok, msg = FL.set_status(tmp, "fl-voided", "planted")
        check("作废样本 -> 已埋设", ok, msg)
        ok, msg = FL.set_evidence(tmp, "fl-voided", "resolved", 2, "钥匙重见天日")
        check("作废样本收回证据", ok, msg)
        ok, msg = FL.set_status(tmp, "fl-voided", "resolved")
        check("作废样本 -> 已收回", ok, msg)
        ok, msg = FL.void_evidence(tmp, "fl-voided", "resolved", "收回引文记错章")
        check("作废收回证据", ok, msg)
        ok, msg = FL.set_status(tmp, "fl-voided", "planted")
        check("作废后已收回 -> 已埋设（状态不自动回滚，由作者改）", ok, msg)

        before_ids = FL.list_ledger(tmp)["overdue_ids"]
        check("回收范围未标记写完时，没有超期", before_ids == [], before_ids)
        ok, msg = FL.mark_scope_written(tmp, "卷", 2)
        check("写范围标记：卷 2 已写完（中文写法归一化）", ok and "volume:2" in str(msg),
              msg)
        ledger_now = FL.list_ledger(tmp)
        ids = ledger_now["overdue_ids"]
        check("超期清单只列 fl-overdue 与 fl-voided",
              sorted(ids) == ["fl-overdue", "fl-voided"], ids)
        check("未到期样本不在超期清单", "fl-notyet" not in ids, ids)
        check("已收回（有证据）样本不在超期清单", "fl-resolved" not in ids, ids)
        check("已放弃样本不在超期清单", "fl-abandoned" not in ids, ids)
        check("已收回（无收回证据的旧状态）不在超期清单（state=resolved）",
              "fl-main" not in ids, ids)
        check("summary.overdue 与清单一致", ledger_now["summary"]["overdue"] == 2,
              ledger_now["summary"])
        check("超期项带 overdue=True 与 resolution_scope_written=True",
              all(r.get("overdue") and r.get("resolution_scope_written")
                  for r in ledger_now["overdue"]), ledger_now.get("overdue"))
        ok, msg = FL.mark_scope_written(tmp, "volume", "2", written=False)
        check("取消已写完标记后超期清空", ok and FL.list_ledger(tmp)["overdue_ids"] == [],
              msg)
        ok, msg = FL.mark_scope_written(tmp, "volume", "2")
        check("再次标记已写完恢复超期", ok and "fl-overdue" in FL.list_ledger(tmp)["overdue_ids"],
              msg)

        print("\n[8] 证据作废：必须写原因，不动原引文/锚点")
        before = _ledger_bytes(tmp)
        anchor_before_void = (FL.get_record(tmp, "fl-overdue") or {}).get("planted_evidence")
        ok, msg = FL.void_evidence(tmp, "fl-overdue", "planted", "  ")
        check("空原因拒", (not ok) and "原因" in str(msg), msg)
        ok, msg = FL.void_evidence(tmp, "fl-overdue", "resolved", "没有这个证据")
        check("没有锚点可作废拒", (not ok) and "没有" in str(msg), msg)
        ok, msg = FL.void_evidence(tmp, "fl-overdue", "planted", "埋点引文抄错了")
        check("写原因作废成功", ok, msg)
        rec_v = FL.get_record(tmp, "fl-overdue") or {}
        check("作废不改埋设锚点/引文",
              rec_v.get("planted_evidence") == anchor_before_void
              and rec_v.get("planted_evidence_void", {}).get("reason")
              == "埋点引文抄错了", rec_v.get("planted_evidence_void"))
        check("作废后 planted_needs_review=False（不是待复核）",
              rec_v.get("planted_needs_review") is False, rec_v)
        v_before = rec_v.get("version")
        ok, msg = FL.void_evidence(tmp, "fl-overdue", "planted", "再作废一次")
        check("重复作废拒绝", (not ok) and "已经作废" in str(msg), msg)
        ok, msg = FL.set_evidence(tmp, "fl-overdue", "planted", 1, "甲把旧钥匙埋进井口")
        check("作废后也不允许替换原锚点", (not ok) and "不可修改" in str(msg), msg)
        rec_v2 = FL.get_record(tmp, "fl-overdue") or {}
        check("作废不倒退版本、原锚点保留",
              rec_v2.get("version") == v_before
              and rec_v2.get("planted_evidence") == rec_v.get("planted_evidence"),
              (rec_v.get("version"), rec_v2.get("version")))
        ok, msg = FL.void_evidence(tmp, "fl-main", "bogus", "x")
        check("非法证据种类拒绝", (not ok), msg)

        print("\n[9] 单个记录读取与汇总")
        one = FL.get_record(tmp, "fl-main")
        check("按 id 读取单条", isinstance(one, dict) and one.get("id") == "fl-main", one)
        check("不存在的 id 返回 None", FL.get_record(tmp, "nope") is None)
        summary = FL.list_ledger(tmp)["summary"]
        check("汇总口径：total=状态计数之和 + overdue + needs_review 数",
              summary["total"] == summary["planned"] + summary["planted"]
              + summary["resolved"] + summary["abandoned"]
              and summary["overdue"] == len(FL.list_ledger(tmp)["overdue"])
              and summary["needs_review"] == 2, summary)
        check("按状态过滤只返回该状态",
              all(r.get("status") == "planned"
                  for r in FL.list_ledger(tmp, status="planned")["records"]))
        FL.ledger_path(tmp).write_text("{not json", encoding="utf-8")
        try:
            FL.list_ledger(tmp)
            got = False
        except FL.LedgerError:
            got = True
        check("读取损坏账本会报错，不静默当空", got)
        FL.ledger_path(tmp).write_text(
            json.dumps({"schema": 1, "written_scopes": [], "records": "oops"},
                       ensure_ascii=False), encoding="utf-8")
        try:
            FL.list_ledger(tmp)
            got2 = False
        except FL.LedgerError:
            got2 = True
        check("records 不是列表会报错", got2)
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
