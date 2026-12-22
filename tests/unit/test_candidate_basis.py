# -*- coding: utf-8 -*-
"""候选依据封条（candidate_basis，2026-12-22）的离线自检。

它只做确定性校验：生成时锁定的来源指纹/输入指纹，在作者选定前重算一次。
本文件钉住：指纹稳定、缺失/变化/版本/路径/输入都会拒收、不调用模型也不写盘。

用法：python tests/unit/test_candidate_basis.py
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

from utils import candidate_basis as cb                           # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                          ("  -> " + str(detail)[:220]) if (detail and not cond) else ""))


def main():
    print("== 候选依据封条 ==")
    print("\n[1] 指纹稳定、内容变化会变")
    a = cb.fingerprint_inputs({"b": [2, 1], "a": "周砚清"})
    b = cb.fingerprint_inputs({"a": "周砚清", "b": [2, 1]})
    c = cb.fingerprint_inputs({"a": "周砚清", "b": [2, 2]})
    check("键序不影响指纹", a == b, (a, b))
    check("输入变化则指纹变化", a != c)
    check("sha256_text 区分空白与正文", cb.sha256_text("a") != cb.sha256_text("a "))

    print("\n[2] 来源引用与文件引用")
    tmp = Path(tempfile.mkdtemp(prefix="nf_cbasis_"))
    try:
        p = tmp / "data" / "setting" / "setting.json"
        p.parent.mkdir(parents=True)
        p.write_text('{"characters": []}', encoding="utf-8")
        ref = cb.file_ref(tmp, "setting", "setting.json", "data/setting/setting.json")
        check("file_ref 产出相对路径 + sha", bool(ref) and ref.get("path") == "data/setting/setting.json"
              and bool(ref.get("sha256")), ref)
        check("文件不存在返回 None（不造假指纹）",
              cb.file_ref(tmp, "missing", "x", "data/no-such-file.json") is None)
        try:
            cb.source_ref(resource_type="", resource_id="x")
            bad = False
        except ValueError:
            bad = True
        check("空 resource_type 被拒", bad)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n[3] 构造依据封条：来源排序、重复拒收")
    src1 = cb.source_ref(resource_type="setting", resource_id="setting.json",
                         path="data/setting/setting.json", sha256="aa")
    src2 = cb.source_ref(resource_type="project", resource_id="project.yaml",
                         path="config/project.yaml", sha256="bb")
    basis = cb.build_basis(workflow="open_variants", step="generate",
                           inputs={"note": "冷一点"}, sources=[src1, src2])
    check("schema/workflow/step 齐全",
          basis.get("schema") == 1 and basis.get("workflow") == "open_variants"
          and basis.get("step") == "generate", basis)
    check("来源按 type/id 排序",
          [r["id"] for r in basis["source_refs"]] == ["project.yaml", "setting.json"],
          basis["source_refs"])
    check("输入指纹已落",
          basis.get("input_fingerprint") == cb.fingerprint_inputs({"note": "冷一点"}))
    try:
        cb.build_basis(workflow="x", step="y", sources=[src1, dict(src1)])
        dup_rejected = False
    except ValueError:
        dup_rejected = True
    check("同一资源重复引用被拒", dup_rejected)

    print("\n[4] 复核：通过 / 来源变化 / 缺少 / 路径变 / 版本变 / 输入变 / 无封条")
    ok = cb.verify_basis(basis, current_sources=[src2, src1])
    check("来源一致时通过", ok["ok"] is True and not ok["problems"], ok)

    changed = dict(basis)
    cur1 = dict(src1, sha256="cc")
    ver = cb.verify_basis(changed, current_sources=[cur1, src2])
    check("来源内容变了 -> source_changed 且不通过",
          ver["ok"] is False and "source_changed" in cb.problem_codes(ver), ver)

    ver = cb.verify_basis(basis, current_sources=[src1])
    check("少了一个来源 -> source_missing 且不通过",
          ver["ok"] is False and "source_missing" in cb.problem_codes(ver), ver)

    moved = dict(src1, path="data/setting/other.json")
    ver = cb.verify_basis(basis, current_sources=[moved, src2])
    check("来源路径变了 -> source_path_changed 且不通过",
          ver["ok"] is False and "source_path_changed" in cb.problem_codes(ver), ver)

    v1 = dict(src1, version=1)
    v2 = dict(src1, version=2)
    b_ver = cb.build_basis(workflow="x", step="y", sources=[v1])
    ver = cb.verify_basis(b_ver, current_sources=[v2])
    check("来源版本变了 -> source_version_changed 且不通过",
          ver["ok"] is False and "source_version_changed" in cb.problem_codes(ver), ver)

    ver = cb.verify_basis(basis, current_sources=[src1, src2],
                          current_inputs={"note": "热一点"})
    check("输入变了 -> inputs_changed 且不通过",
          ver["ok"] is False and "inputs_changed" in cb.problem_codes(ver), ver)
    check("输入未变时通过",
          cb.verify_basis(basis, current_sources=[src1, src2],
                          current_inputs={"note": "冷一点"})["ok"] is True)

    ver = cb.verify_basis(None, current_sources=[src1, src2])
    check("空/坏封条 -> basis_invalid",
          ver["ok"] is False and "basis_invalid" in cb.problem_codes(ver), ver)

    print("\n" + "=" * 60)
    print("  通过 %d / 失败 %d" % (len(PASS), len(FAIL)))
    for f in FAIL:
        print("    -", f)
    print("=" * 60)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
