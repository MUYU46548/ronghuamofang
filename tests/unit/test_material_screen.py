# -*- coding: utf-8 -*-
"""素材 AI 初筛（P1，2026-12-27）自检。

钉住五件事：
| 编号 | 判据 |
|---|---|
| S1 | 按批调用、批内只看自己的文件；近似重复不先被去掉 |
| S2 | 引文必须逐字命中原文；对不上就丢弃，不把模型猜测当证据 |
| S3 | 冲突候选只进 `manual_conflicts.json` 的**待裁**队列；噪音只提示，不自动判否 |
| S4 | 作废/过大文件不混进批次；失败不覆盖上一次成功报告 |
| S5 | 作者裁完后，裁决能进 `status_context_section()`（回灌闭环） |
"""
import io
import json
import shutil
import sys
import tempfile
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  → " + str(detail)[:240]) if detail else ""))


class _FakeScreen:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def _post_chat(self, messages, temperature=None, max_tokens=None):
        self.calls.append(messages)
        text = self.responses.pop(0)
        if isinstance(text, Exception):
            raise text
        return text, {"prompt_tokens": 100, "completion_tokens": 50}, "fake-screen", "stop"


def _write(p: Path, text: str):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def _resp(conflicts, noise):
    return json.dumps({"conflicts": conflicts, "noise": noise}, ensure_ascii=False)


def main():
    from utils import material_screen as ms
    from utils import manual_conflicts as mc
    from utils import material_state as ms_state

    tmp = Path(tempfile.mkdtemp(prefix="nf_screen_"))
    try:
        raw = tmp / "materials" / "raw"
        _write(raw / "a" / "甲.md",
               "# 角色：甲\n\n甲今年二十岁。这是他的正式角色卡，记着他的来历和习惯。\n\n"
               "渡口的船每天酉时靠岸。甲总在一旁看船工收缆。\n")
        _write(raw / "b" / "甲.md",
               "# 甲（旧稿）\n\n甲今年三十岁。旧稿只写了这一条年龄，别的都散了。\n\n"
               "渡口的船每天卯时靠岸。\n")
        _write(raw / "c" / "随手记.md",
               "TODO 待补\n这一篇只是临时记两笔，等有灵感再写。\n")
        _write(raw / "d" / "乙.md", "# 角色：乙\n\n乙是渡口的船夫。\n")
        _write(raw / "big" / "大文件.md", ("这是一段很长但还没整理完的素材。\n" * 30))
        _write(raw / "README.md", "# materials/raw\n\n这里是目录说明，不是素材。\n")
        (raw / "x.pdf").write_bytes(b"%PDF-1.4 fake")
        raw_before = {p.relative_to(raw).as_posix(): p.read_bytes()
                      for p in raw.rglob("*") if p.is_file()}

        r1 = _resp([
            {
                "name": "甲", "field": "年龄", "question": "甲现在多大？",
                "values": [
                    {"value": "二十岁", "file": "a/甲.md", "quote": "甲今年二十岁。"},
                    {"value": "三十岁", "file": "b__甲.md", "quote": "甲今年三十岁。"},
                ],
                "suggestion": "偏向二十岁", "reason": "两份角色卡年龄不同",
            },
            {
                "name": "假候选", "field": "年龄",
                "values": [
                    {"value": "十岁", "file": "a/甲.md", "quote": "甲今年十岁。"},
                    {"value": "四十岁", "file": "b/甲.md", "quote": "甲今年四十岁。"},
                ],
            },
            {
                "name": "渡口", "field": "靠岸时间",
                "values": [
                    {"value": "酉时", "file": "a__甲.md",
                     "quote": "渡口的船每天酉时靠岸。"},
                    {"value": "卯时", "file": "b/甲.md",
                     "quote": "渡口的船每天卯时靠岸。"},
                ],
            },
        ], [])
        r2 = _resp([], [
            {"file": "c/随手记.md", "reason": "只有待办和占位",
             "quote": "TODO 待补"},
            {"file": "z/不存在.md", "reason": "批外文件", "quote": "不在本批"},
            {"file": "d/乙.md", "reason": "引文对不上", "quote": "乙是船工。"},
        ])

        print("\n[S1/S2] 分批 + 文件别名 + 引文核验")
        client = _FakeScreen([r1, r2])
        ok, msg, report = ms.screen_materials(
            cfg={}, client=client, root=str(tmp), max_files=2,
            max_single_file_chars=200)
        check("S1 初筛成功", ok and report is not None, msg)
        check("S1 按 2 篇一批，共 2 批", report["counts"]["batches"] == 2
              and len(client.calls) == 2,
              (report["counts"].get("batches"), len(client.calls)))
        c0 = "\n".join(m["content"] for m in client.calls[0])
        c1 = "\n".join(m["content"] for m in client.calls[1])
        check("S1 批 1 只含 a/b 两篇",
              "a/甲.md" in c0 and "b/甲.md" in c0 and "c/随手记.md" not in c0)
        check("S1 批 2 只含 c/d 两篇",
              "c/随手记.md" in c1 and "d/乙.md" in c1 and "a/甲.md" not in c1)
        check("S1 近似重复没有被预先丢掉（a/b 都在）",
              "a/甲.md" in c0 and "b/甲.md" in c0)
        check("S1 过大文件不混进批次",
              "big/大文件.md" not in c0 and "big/大文件.md" not in c1
              and report["counts"]["oversize_skipped"] == 1,
              report.get("skipped"))
        check("S1 元文件/不支持类型不进批次",
              "README.md" not in c0 + c1 and "x.pdf" not in c0 + c1
              and report["counts"]["meta"] == 1
              and report["counts"]["unsupported"] == 1,
              report["counts"])
        check("S2 引文对不上的冲突被丢弃", report["counts"]["conflicts"] == 2,
              [c["name"] for c in report["conflicts"]])
        check("S2 用归一化文件名也能认回原 rel",
              any(v["file"] == "b/甲.md" for c in report["conflicts"] for v in c["values"]))
        check("S2 引文对不上的噪音被丢弃",
              [n["rel"] for n in report["noise"]] == ["c/随手记.md"],
              report["noise"])
        check("S2 丢弃计数可见", report["counts"]["dropped"] >= 2,
              report["counts"])

        print("\n[S3] 只产候选，不自动判否")
        man = mc.load(tmp)
        check("S3 两处冲突进入待裁队列", len(man["conflicts"]) == 2,
              [(c.get("id"), c.get("name")) for c in man["conflicts"]])
        check("S3 进队列的条目带 AI 来源且未裁",
              all(c.get("origin") == "ai-screen" and not c.get("decided")
                  for c in man["conflicts"]),
              [(c.get("origin"), c.get("decided")) for c in man["conflicts"]])
        check("S3 没有一个素材被写进台账",
              not (tmp / "data" / "setting" / "materials_ledger.json").exists())
        check("S3 没有决策账本记录（没替作者签字）",
              not (tmp / "data" / "setting" / "decision_ledger.json").exists())
        raw_after = {p.relative_to(raw).as_posix(): p.read_bytes()
                     for p in raw.rglob("*") if p.is_file()}
        check("S3 素材正文未被改写", raw_after == raw_before)

        print("\n[S4] 失败不覆盖上次成功报告")
        before = ms.screen_path(tmp).read_text(encoding="utf-8")
        fail = _FakeScreen(["这不是 JSON", "{}"])
        ok2, msg2, rep2 = ms.screen_materials(
            cfg={}, client=fail, root=str(tmp), max_files=2,
            max_single_file_chars=200)
        check("S4 坏 JSON 判失败", not ok2 and "第 1/2 批" in msg2, msg2)
        check("S4 旧报告字节不变", ms.screen_path(tmp).read_text(encoding="utf-8") == before)
        check("S4 失败不追加待裁冲突", len(mc.load(tmp)["conflicts"]) == 2)

        print("\n[S5] 作者裁完 → 回灌下一轮提示词")
        age = next(c for c in report["conflicts"] if c["name"] == "甲")
        ok_r = mc.resolve(str(tmp), age["id"], "二十岁", "作者确认用二十岁这一版")[0]
        check("S5 作者裁决写入", ok_r)
        ok3, msg3, rep3 = ms.screen_materials(
            cfg={}, client=_FakeScreen([r1, r2]), root=str(tmp),
            max_files=2, max_single_file_chars=200)
        check("S5 重跑不重复追加", ok3 and len(mc.load(tmp)["conflicts"]) == 2
              and rep3["counts"]["queued_conflicts"] == 0,
              (msg3, rep3["counts"].get("queued_conflicts")))
        ctx = ms_state.status_context_section(
            tombstone_path=str(tmp / "data" / "setting" / "tombstones.json"),
            audit_path=str(tmp / "data" / "setting" / "merge_audit.json"),
            manual_root=str(tmp))
        check("S5 裁决进入下一轮提示词",
              "作者已裁决的说法" in ctx and "采用“二十岁”" in ctx
              and "作者确认用二十岁这一版" in ctx, ctx[:300])

        print("\n[S6] engine:self 预检返回 400（不排注定失败的 job）")
        try:
            import nf_api_domains.materials as api_materials
            orig_load = api_materials.api.load_all
            orig_client = api_materials.api._client_for_env
            api_materials.api.load_all = lambda: (
                {"engine": "self"}, {"book": {"title": "测试书"}})

            def _no_client(*_a, **_k):
                raise RuntimeError("引擎不可用")

            api_materials.api._client_for_env = _no_client
            try:
                code, payload = api_materials.handle_materials_screen_start(None, {})
            finally:
                api_materials.api.load_all = orig_load
                api_materials.api._client_for_env = orig_client
            check("S6 self 引擎预检 400",
                  code == 400 and payload.get("ok") is False
                  and "引擎不可用" in (payload.get("error") or ""),
                  (code, payload.get("error")))
        except Exception as e:                              # noqa: BLE001
            check("S6 self 引擎预检 400", False, e)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n" + "=" * 70)
    print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    if FAIL:
        print("FAIL:", FAIL)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
