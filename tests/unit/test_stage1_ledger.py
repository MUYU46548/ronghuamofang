# -*- coding: utf-8 -*-
"""阶段 1 素材台账接线（P0，2026-12-27）回归。

钉三件事：
| 编号 | 判据 |
|---|---|
| R1 | 被作者判否的素材不进 stage1 任务正文（真实 inline 后 markdown 零命中） |
| R2 | 进料回执落盘：每份候选有 status；零产出可点出；复用轮 reused=true |
| R3 | 待归并输入超单次内联上限 → 开跑前明确拒绝（不是 WARN 后少给几篇） |
| R4 | 全部素材都被判否 → 明确失败，不静默复用旧设定集 |
| R1b | 作者在素材裁决面板拍过的板进入任务正文（下一轮归并照办） |
"""
import io
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
os.environ.pop("NF_ROOT", None)

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  → " + str(detail)[:240]) if detail else ""))


class Prog:
    def __init__(self):
        self.done = []
        self.failed = []

    def mark_stage_done(self, n):
        self.done.append(n)

    def set_stage(self, n, status, **kw):
        if status == "failed":
            self.failed.append(kw.get("error") or "")


class TripwireClient:
    """只记录被调用次数；超限/全判否时不该走到模型。"""

    def __init__(self):
        self.wrote = 0
        self.ran = 0

    def write_task(self, task_dir, name, content):
        self.wrote += 1
        p = Path(task_dir) / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
        return p

    def run_task(self, task_file, **kw):
        self.ran += 1
        return {"exit_code": 0, "stdout_tail": "(tripwire)", "tokens": 0,
                "tokens_out": 0, "cost_yuan": 0.0, "requests": 1}


def main():
    from utils.fake_client import FakeClient
    from utils import material_ledger as ml
    from utils import manual_conflicts as mc
    from utils.llm_client import inline_inputs
    import stage1_consolidate as s1

    tmp = Path(tempfile.mkdtemp(prefix="nf_s1ledger_"))
    cwd = os.getcwd()
    try:
        raw = tmp / "materials" / "raw"
        (tmp / "data").mkdir()
        raw.mkdir(parents=True)
        shutil.copytree(REPO / "prompts", tmp / "prompts",
                        ignore=shutil.ignore_patterns("history", "factory", "reference"))
        keep = raw / "保留_角色卡.md"
        bad = raw / "噪音_废弃.md"
        keep.write_text("# 角色：保留\n\nKEEP_MARKER_UNIQUE\n", encoding="utf-8")
        bad.write_text("# 角色：噪音\n\nBAD_MARKER_UNIQUE\n", encoding="utf-8")
        sha_bad = ml.sha256_file(bad)
        r = ml.decide(tmp, [sha_bad], "reject", "明显噪音，不用", names={sha_bad: "噪音_废弃.md"})
        check("R0 台账拒绝写入", r.get("ok") and ml.rejected_hashes(tmp),
              r)
        mc.save(tmp, {"conflicts": [
            {"id": "c-age", "name": "保留", "field": "年龄",
             "values": [{"value": "30", "file": "保留_角色卡.md"},
                        {"value": "32", "file": "保留_角色卡.md"}]},
        ]})
        mc.resolve(tmp, "c-age", "30", "作者确认")

        os.chdir(tmp)
        proj = {"materials": {"use_scraps": False}, "vault": {}, "book": {}}
        p = Prog()
        ok, msg = s1.run_stage(
            {}, proj, p, None, None, client=FakeClient(),
            task_dir=str(tmp / "data" / "state" / "tasks"),
            run_id="run-ledger-1", with_scraps=False)
        check("R1 stage1 完成", ok, msg)
        check("R1 阶段标 done", p.done == [1] and not p.failed, (p.done, p.failed))

        task_file = tmp / "data" / "state" / "tasks" / "stage1_setting.md"
        body = task_file.read_text(encoding="utf-8")
        inlined, _missing = inline_inputs(body)
        check("R1 被否决素材正文**零命中**（真实 inline）",
              "BAD_MARKER_UNIQUE" not in inlined, "→ 被否决素材仍被内联")
        check("R1 未否决素材正文在", "KEEP_MARKER_UNIQUE" in inlined)
        check("R1b 作者已裁决进入任务正文",
              "作者已裁决的说法" in inlined and "采用“30”" in inlined)
        manifest = json.loads((tmp / "data" / "setting" / "materials_manifest.json")
                              .read_text(encoding="utf-8"))
        check("R1 manifest 只剩未否决素材",
              manifest["count"] == 1
              and all("噪音" not in m.get("rel", "") for m in manifest["materials"]),
              manifest.get("materials"))

        rcpt = ml.load_receipt(tmp)
        check("R2 回执落盘", bool(rcpt) and rcpt.get("ok") is True, rcpt and rcpt.get("error"))
        items = {it["name"]: it for it in (rcpt or {}).get("items") or []}
        check("R2 每份候选都有 status",
              items.get("保留_角色卡.md", {}).get("status") == "pending"
              and items.get("噪音_废弃.md", {}).get("status") == "rejected",
              {k: v.get("status") for k, v in items.items()})
        check("R2 计数一致", (rcpt or {}).get("counts", {}).get("pending") == 1
              and (rcpt or {}).get("counts", {}).get("rejected") == 1,
              (rcpt or {}).get("counts"))
        out = (rcpt or {}).get("output") or {}
        check("R2 零产出可点出（FakeClient 的 setting 不引用素材）",
              out.get("available") is True and len(out.get("zero_output") or []) == 1,
              out.get("zero_output"))

        print("\n[R2b] 第二轮指纹不变 → reused，不再调用模型")
        p2 = Prog()
        ok2, msg2 = s1.run_stage(
            {}, proj, p2, None, None, client=FakeClient(),
            task_dir=str(tmp / "data" / "state" / "tasks"),
            run_id="run-ledger-2", with_scraps=False)
        rcpt2 = ml.load_receipt(tmp)
        check("R2b 第二轮完成且 reused", ok2 and rcpt2.get("reused") is True, msg2)
        check("R2b reused 仍带 output 覆盖", ((rcpt2.get("output") or {})
                                             .get("available") is True),
              rcpt2.get("output"))

        print("\n[R4] 全部素材判否 → 明确失败，不复用旧设定")
        sha_keep = ml.sha256_file(keep)
        ml.decide(tmp, [sha_keep], "reject", "全不要了", names={sha_keep: "保留_角色卡.md"})
        p3 = Prog()
        ok3, msg3 = s1.run_stage(
            {}, proj, p3, None, None, client=TripwireClient(),
            task_dir=str(tmp / "data" / "state" / "tasks"),
            run_id="run-ledger-3", with_scraps=False)
        check("R4 全部判否 → 失败", (not ok3) and "全部被作者判否" in msg3, msg3)
        check("R4 没调用模型", p3.failed and "全部被作者判否" in p3.failed[0],
              p3.failed)

        print("\n[R3] 超单次内联上限 → 开跑前明确拒绝")
        tmp2 = Path(tempfile.mkdtemp(prefix="nf_s1big_"))
        try:
            raw2 = tmp2 / "materials" / "raw"
            raw2.mkdir(parents=True)
            (tmp2 / "data").mkdir()
            shutil.copytree(REPO / "prompts", tmp2 / "prompts",
                            ignore=shutil.ignore_patterns("history", "factory", "reference"))
            (raw2 / "大素材.md").write_text("大" * 240000, encoding="utf-8")
            os.chdir(tmp2)
            client = TripwireClient()
            p4 = Prog()
            ok4, msg4 = s1.run_stage(
                {}, {"materials": {"use_scraps": False}, "vault": {}, "book": {}},
                p4, None, None, client=client,
                task_dir=str(tmp2 / "data" / "state" / "tasks"),
                run_id="run-ledger-4", with_scraps=False)
            check("R3 超限 → 失败", (not ok4) and "超过单次内联上限" in msg4, msg4)
            check("R3 没调用模型（开跑前拒绝）", client.ran == 0 and client.wrote == 0,
                  (client.wrote, client.ran))
            rc = ml.load_receipt(tmp2)
            its = (rc or {}).get("items") or []
            check("R3 回执把待归并标成 over_budget",
                  bool(rc) and rc.get("ok") is False
                  and any(it.get("status") == "over_budget" for it in its),
                  [it.get("status") for it in its])
        finally:
            os.chdir(tmp)
            shutil.rmtree(tmp2, ignore_errors=True)
    finally:
        os.chdir(cwd)
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n" + "=" * 70)
    print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    if FAIL:
        print("FAIL:", FAIL)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
