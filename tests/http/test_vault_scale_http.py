# -*- coding: utf-8 -*-
"""存量库整理的规模与分页（2026-12-06，接着 12-05 那张卡的“上千文件没验”）。

## 为什么有这个测试

`提炼整理` 的候选预览原来写死 `limit: 40`，而且**不说还有多少条**：界面显示
“候选 40 条”，下面只列 10 条 —— 一个 1200 份资料的库，用户看到的是 40，
剩下 1160 条既看不见也没提示。轻则以为整理完了，重则导出后才发现多出一堆。

本文件钉两件事：

1. **分页真的有**（`offset` / `limit` / `total` / `truncated`）：
   - 第 1 页 40 条、第 2 页 40 条、两页不重叠；
   - 最后一页按余数给、翻过头给 0 条但 `total` 不丢；
   - 非法 `offset` / `limit` → 400 说清，不静默当 0。
2. **上千文件的耗时**：1200 份资料（约 1 MB 纯文本）下，盘点 / 候选 / 导出预演
   各自在 60~90 秒内完成（真实实测约 0.2~1.4s，阈值留足余量；
   若退化成 O(n²) 或每份读多遍，这里会红）。

用法：python tests/http/test_vault_scale_http.py
"""
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = Path(__file__).resolve().parents[2]
PY = sys.executable
PASS, FAIL = [], []
N_FILES = 1200


def free_port(start):
    for p in range(start, start + 80):
        with socket.socket() as s:
            s.settimeout(0.2)
            if s.connect_ex(("127.0.0.1", p)) != 0:
                return p
    raise RuntimeError("找不到空闲端口")


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  → " + str(detail)[:240]) if detail else ""))


def req(base, method, path, body=None, timeout=120):
    data = (json.dumps(body or {}, ensure_ascii=False).encode("utf-8")
            if method == "POST" else None)
    r = urllib.request.Request(base + path, data=data, method=method,
                               headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            payload = json.loads(e.read().decode("utf-8"))
        except Exception:                                    # noqa: BLE001
            payload = {}
        return e.code, payload


def force_agent_mode_off(system_yaml: Path):
    p = Path(system_yaml)
    if not p.exists():
        return
    lines = p.read_text(encoding="utf-8").splitlines()
    out = []
    for ln in lines:
        if ln.strip().startswith("agent_mode:"):
            indent = ln[:len(ln) - len(ln.lstrip())]
            out.append(indent + "agent_mode: false   # 测试环境强制标准模式")
        else:
            out.append(ln)
    p.write_text("\n".join(out) + "\n", encoding="utf-8")


def build_project():
    tmp = Path(os.path.realpath(tempfile.mkdtemp(prefix="nf_vscale_")))
    shutil.copytree(ROOT / "scripts", tmp / "scripts",
                    ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(ROOT / "config", tmp / "config",
                    ignore=shutil.ignore_patterns("history"))
    for d in ("data/state", "data/setting", "materials/raw"):
        (tmp / d).mkdir(parents=True, exist_ok=True)
    (tmp / "config" / "project.yaml").write_text(
        'book:\n  name: "规模验收"\n  chapters: 1\n', encoding="utf-8")
    force_agent_mode_off(tmp / "config" / "system.yaml")
    return tmp


def build_vault():
    """1200 份资料：名字唯一、正文 > MIN_CONTENT（80 字），分布到 12 个目录。"""
    base = Path(os.path.realpath(tempfile.mkdtemp(prefix="nf_vscale_src_")))
    body = ("这是第 %d 份设定资料的开头。为了让盘点把它算作资料而不是元文件，"
            "这里写足八十个字以上；内容本身不重要，重要的是数量与目录结构。")
    dirs = ["设定/人物", "设定/地点", "设定/势力", "设定/体系", "设定/杂项",
            "资料/卷一", "资料/卷二", "资料/卷三", "笔记/甲", "笔记/乙",
            "草稿/旧", "草稿/新"]
    for i in range(N_FILES):
        d = base / dirs[i % len(dirs)]
        d.mkdir(parents=True, exist_ok=True)
        (d / ("资料%04d.md" % i)).write_text(
            "---\nname: 资料%04d\n---\n\n# 资料%04d\n\n%s\n"
            % (i, i, body % i), encoding="utf-8")
    return base


def main():
    tmp = build_project()
    vault = build_vault()
    port = free_port(8990)
    base = "http://127.0.0.1:%d" % port
    proc = None
    try:
        env = dict(os.environ)
        env["NF_LICENSE_ACK"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        proc = subprocess.Popen(
            [PY, str(ROOT / "scripts" / "nf_api.py"), "--port", str(port),
             "--root", str(tmp)],
            cwd=str(tmp), env=env,
            stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
        ready = False
        for _ in range(100):
            try:
                if req(base, "GET", "/health", timeout=5)[0] == 200:
                    ready = True
                    break
            except Exception:                                # noqa: BLE001
                time.sleep(0.4)
        check("nf_api 起来了", ready)
        if not ready:
            return 1

        print("\n【V1】盘点 1200 份的耗时")
        t0 = time.time()
        code, d = req(base, "GET", "/vault/plan?dir=" + urllib.parse.quote(str(vault)))
        dt = time.time() - t0
        plan = d.get("plan") or {}
        check("盘点 200", code == 200 and d.get("ok") is True, (code, d))
        check("识别的 .md = 1200", plan.get("total_md") == N_FILES, plan.get("total_md"))
        check("算资料 = 1200（不是全被当元文件）", plan.get("docs") == N_FILES,
              plan.get("docs"))
        check("盘点耗时 < 60s（实测 %.2fs）" % dt, dt < 60, dt)

        print("\n【V2】分页：第 1 页 / 第 2 页 / 最后一页 / 翻过头")
        t0 = time.time()
        code, d = req(base, "POST", "/vault/candidates",
                      {"dir": str(vault), "limit": 40, "offset": 0})
        dt = time.time() - t0
        res = d.get("result") or {}
        p1 = res.get("candidates") or []
        check("候选 200", code == 200 and d.get("ok") is True, (code, d))
        check("第 1 页 40 条", len(p1) == 40, len(p1))
        check("total = 1200（不是只报本页）", res.get("total") == N_FILES, res.get("total"))
        check("truncated = 1160（还说清后面还有多少）",
              res.get("truncated") == N_FILES - 40, res.get("truncated"))
        check("候选耗时 < 60s（实测 %.2fs）" % dt, dt < 60, dt)

        code, d2 = req(base, "POST", "/vault/candidates",
                       {"dir": str(vault), "limit": 40, "offset": 40})
        res2 = d2.get("result") or {}
        p2 = res2.get("candidates") or []
        check("第 2 页 40 条", len(p2) == 40, len(p2))
        check("offset 回显 = 40", res2.get("offset") == 40, res2.get("offset"))
        check("两页不重叠",
              not ({c["source"] for c in p1} & {c["source"] for c in p2}),
              (len(p1), len(p2)))

        code, d3 = req(base, "POST", "/vault/candidates",
                       {"dir": str(vault), "limit": 40, "offset": 1180})
        res3 = d3.get("result") or {}
        check("最后一页按余数给（20 条）", len(res3.get("candidates") or []) == 20,
              len(res3.get("candidates") or []))
        check("最后一页 truncated = 0", res3.get("truncated") == 0, res3.get("truncated"))

        code, d4 = req(base, "POST", "/vault/candidates",
                       {"dir": str(vault), "limit": 40, "offset": 9999})
        res4 = d4.get("result") or {}
        check("翻过头 200 且 0 条（不是报错也不是全量）",
              code == 200 and (res4.get("candidates") or []) == [],
              (code, len(res4.get("candidates") or [])))
        check("翻过头 total 仍为 1200", res4.get("total") == N_FILES, res4.get("total"))

        code, d5 = req(base, "POST", "/vault/candidates", {"dir": str(vault), "limit": 0})
        res5 = d5.get("result") or {}
        check("limit=0 = 全部（1200 条）", len(res5.get("candidates") or []) == N_FILES,
              len(res5.get("candidates") or []))

        print("\n【V3】非法分页参数 → 400 说清（不静默当 0）")
        for body, label in (({"dir": str(vault), "offset": -1}, "offset=-1"),
                            ({"dir": str(vault), "limit": "abc"}, "limit=abc"),
                            ({"dir": str(vault), "offset": "x"}, "offset=x")):
            code, dd = req(base, "POST", "/vault/candidates", body)
            check("%s → 400" % label, code == 400, (code, dd.get("error")))
            check("%s 的错误话术点名参数" % label,
                  ("offset" in (dd.get("error") or "") or
                   "limit" in (dd.get("error") or "")), dd.get("error"))

        print("\n【V4】导出预演：一次处理全部（不是只导出本页），耗时可见")
        t0 = time.time()
        code, d6 = req(base, "POST", "/vault/export",
                       {"dir": str(vault), "write": False, "batch_size": 10,
                        # 用 markdown 模式指到项目内目录：夹具没绑 Obsidian 库，
                        # 默认 obsidian 模式会（正确地）回“没配库路径”
                        "mode": "markdown", "out": str(tmp / "vault_out")})
        dt = time.time() - t0
        check("导出预演 200", code == 200 and d6.get("ok") is True, (code, d6.get("error")))
        check("预演覆盖全部 1200 条（不是 40）", len(d6.get("written") or []) == N_FILES,
              len(d6.get("written") or []))
        check("导出预演耗时 < 90s（实测 %.2fs）" % dt, dt < 90, dt)
        check("没真写盘（dry_run）", d6.get("dry_run") is True, d6.get("dry_run"))

        print("\n【V5】界面不再写死 40 且必须显示总数/翻页")
        src = (ROOT / "console" / "src" / "VaultOrganizePanel.vue").read_text(
            encoding="utf-8")
        check("有 offset 参数", "offset" in src)
        check("有翻页按钮（上一页/下一页）", "上一页" in src and "下一页" in src)
        check("显示总数（total）", "cands.total" in src)
        check("列表不再 slice(0,10) 偷偷藏条", "slice(0, 10)" not in src)
    finally:
        if proc:
            try:
                proc.terminate()
                proc.wait(timeout=10)
            except Exception:                                # noqa: BLE001
                pass
        shutil.rmtree(tmp, ignore_errors=True)
        shutil.rmtree(vault, ignore_errors=True)

    print("\n" + "=" * 66)
    print("合计: %d 通过 / %d 失败" % (len(PASS), len(FAIL)))
    print("=" * 66)
    for f in FAIL:
        print("   x " + f)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
