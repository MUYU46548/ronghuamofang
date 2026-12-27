# -*- coding: utf-8 -*-
"""“重新归并清理”接线自检（P2 加固，2026-12-27）。

钉住三件事：
1. POST /materials/remerge 带 cleanup=true 时，把 stage1_cleanup 一路交给
   act_run_stage；普通重归并不传。
2. 清理模式在 self 引擎（不调模型）下直接 400，不排注定失败的 job。
3. orchestrator.run 接收 cleanup_stage1 并把它只交给阶段 1 的 run_stage。
"""
import inspect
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
                           ("  → " + str(detail)[:260]) if detail else ""))


def main():
    import nf_api
    from nf_api_domains import materials_write as mw

    tmp = Path(tempfile.mkdtemp(prefix="stage1_cleanup_entry_"))
    (tmp / "data" / "setting").mkdir(parents=True)
    mp = tmp / "data" / "setting" / "materials_manifest.json"
    mp.write_text(json.dumps({"_fingerprint": "old-fp"}), encoding="utf-8")

    orig = {
        "act_run_stage": nf_api.act_run_stage,
        "start_job": nf_api.start_job,
        "load_all": nf_api.load_all,
        "client_for_env": nf_api._client_for_env,
        "root": nf_api.ROOT,
        "orch_run": nf_api.orch_run,
        "client_or_none": nf_api._client_or_none_for_self,
    }
    try:
        nf_api.ROOT = tmp
        nf_api.load_all = lambda: ({"engine": "dsh"}, {})
        nf_api._client_for_env = lambda cfg, role: object()

        print("\n[1] 素材写入域：cleanup=true 把开关交给 act_run_stage")
        calls, jobs = [], []

        def fake_act(cfg, only_stage, from_stage, **kw):
            calls.append({"only": only_stage, "from": from_stage, **kw})
            return lambda: (True, "ok")

        def fake_start(kind, fn):
            jobs.append(kind)
            return "job-clean", None

        nf_api.act_run_stage = fake_act
        nf_api.start_job = fake_start
        code, d = mw.handle_materials_remerge(None, {"cleanup": True})
        check("cleanup 返回 202 且带 job_id",
              code == 202 and d.get("job_id") == "job-clean"
              and d.get("cleanup") is True, (code, d))
        check("cleanup 把 stage1_cleanup=True 传给 act_run_stage",
              bool(calls) and calls[-1].get("stage1_cleanup") is True, calls)
        check("cleanup 的 job kind 标成 remerge_cleanup",
              jobs == ["remerge_cleanup"], jobs)
        check("cleanup 触发前清掉旧指纹（强制全量）",
              json.loads(mp.read_text(encoding="utf-8")).get("_fingerprint") is None)

        print("\n[2] 普通重归并不带 cleanup")
        calls.clear(); jobs.clear()
        mp.write_text(json.dumps({"_fingerprint": "old-fp"}), encoding="utf-8")
        code, d = mw.handle_materials_remerge(None, {})
        check("普通重归并返回 202 且 cleanup=false",
              code == 202 and d.get("cleanup") is False, (code, d))
        check("普通重归并不传 stage1_cleanup",
              bool(calls) and "stage1_cleanup" not in calls[-1], calls)
        check("普通重归并 job kind 仍是 remerge",
              jobs == ["remerge"], jobs)

        print("\n[3] self 引擎下 cleanup 直接 400")
        calls.clear(); jobs.clear()
        mp.write_text(json.dumps({"_fingerprint": "keep-fp"}), encoding="utf-8")

        def _no_model(cfg, role):
            raise RuntimeError("self 引擎不调用模型")

        nf_api._client_for_env = _no_model
        code, d = mw.handle_materials_remerge(None, {"cleanup": True})
        check("self 引擎的 cleanup → 400",
              code == 400 and "当前引擎不可用" in (d.get("error") or ""), (code, d))
        check("self 引擎的 cleanup 不排 job、不传 act",
              not jobs and not calls, (jobs, calls))
        check("被拒时不改指纹",
              json.loads(mp.read_text(encoding="utf-8")).get("_fingerprint") == "keep-fp")

        print("\n[4] act_run_stage：只有 cleanup 才把 cleanup_stage1 交给 orch_run")
        nf_api.act_run_stage = orig["act_run_stage"]
        nf_api._client_for_env = lambda cfg, role: object()
        nf_api._client_or_none_for_self = lambda cfg, role="default": None
        seen = {}

        def fake_orch(**kw):
            seen.clear()
            seen.update(kw)
            return 0

        nf_api.orch_run = fake_orch
        nf_api.act_run_stage({}, 1, 1, stage1_cleanup=True)()
        check("stage1_cleanup=True → orch_run 收到 cleanup_stage1=True",
              seen.get("cleanup_stage1") is True, seen)
        nf_api.act_run_stage({}, 1, 1)()
        check("普通调用不传 cleanup_stage1",
              "cleanup_stage1" not in seen, seen)

        print("\n[5] 运行层签名与接线")
        import orchestrator
        import stage1_consolidate
        check("stage1.run_stage 接收 cleanup",
              "cleanup" in inspect.signature(stage1_consolidate.run_stage).parameters)
        check("orchestrator.run 接收 cleanup_stage1",
              "cleanup_stage1" in inspect.signature(orchestrator.run).parameters)
        src = (REPO / "scripts" / "orchestrator.py").read_text(encoding="utf-8")
        check("orchestrator 只对阶段 1 加 cleanup 参数",
              'if n == 1 and cleanup_stage1:' in src
              and '_extra["cleanup"] = True' in src)
    finally:
        nf_api.act_run_stage = orig["act_run_stage"]
        nf_api.start_job = orig["start_job"]
        nf_api.load_all = orig["load_all"]
        nf_api._client_for_env = orig["client_for_env"]
        nf_api.ROOT = orig["root"]
        nf_api.orch_run = orig["orch_run"]
        nf_api._client_or_none_for_self = orig["client_or_none"]
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n" + "=" * 70)
    print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    if FAIL:
        print("FAIL:", FAIL)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
