# -*- coding: utf-8 -*-
"""守卫：运行时源码不得写死本机绝对路径（2026-12-23 · 卡 9997f63c）。

用户原话：“绒花墨坊连接 MCP、技能、DSH 专用插件也不得写死路径（本来就是要发布的公开应用）。”
规则：
  1. 运行时入口（scripts/ 的 .py 字符串字面量，排除 docstring；console/main、console/preload、
     console/src 去掉注释后的正文）不得出现带盘符的绝对路径（C:\\... / E:\\...）或 /Users/<name>/；
  2. 任何源码（含注释/docstring）不得出现本机私有路径字样（真实用户名 / 仓库名 / 盘符代码目录）。
说明：说明性 docstring 里抽象示例（如 `C:\\Users\\x`）允许存在，但禁止真实用户名/仓库路径。
"""
import ast
import io
import re
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = Path(__file__).resolve().parents[2]
PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  → " + str(detail)[:240]) if detail else ""))


DRIVE_PATH = re.compile(r"(?<![A-Za-z0-9_])[A-Za-z]:[\\/](?!%|\\$|\\)")
USER_PATH = re.compile(r"/(?:Users|home)/[A-Za-z0-9_.-]+/")
# 只认路径形状（本机用户名、仓库名、盘符代码目录）；
# 不误伤公开作者署名或 GitHub 用户名。
PRIVATE_PATH = re.compile(
    r"Users[\\/]+" + "muyu"
    + r"|" + "muyu" + r"[\\/]+AppData"
    + "|" + "Cang" + "Ku"
    + r"|[A-Za-z]:[\\/]+" + "CODE" + r"\b",
    re.IGNORECASE,
)


def py_code_strings(path):
    """返回 [(lineno, string)]：排除模块/类/函数 docstring 的字符串常量。"""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    doc_nodes = set()
    for n in ast.walk(tree):
        if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            if n.body and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant) \
                    and isinstance(n.body[0].value.value, str):
                doc_nodes.add(id(n.body[0].value))
    out = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in doc_nodes:
            out.append((getattr(n, "lineno", 0), n.value))
    return out


def strip_js_comments(src):
    src = re.sub(r"/\*[\s\S]*?\*/", "", src)
    return re.sub(r"(^|[^:])//[^\n]*", r"\1", src)


def main():
    py_files = [p for p in (ROOT / "scripts").rglob("*.py") if "__pycache__" not in str(p)]
    js_files = []
    for sub in ("console/main", "console/preload", "console/src"):
        for ext in ("*.js", "*.mjs", "*.cjs", "*.vue"):
            js_files.extend((ROOT / sub).rglob(ext))

    drive_hits = []
    for p in py_files:
        try:
            strings = py_code_strings(p)
        except SyntaxError as e:
            FAIL.append("Python 语法错误 " + str(p))
            print("  [FAIL] Python 语法错误 %s: %s" % (p, e))
            continue
        for ln, s in strings:
            if DRIVE_PATH.search(s) or USER_PATH.search(s):
                drive_hits.append("%s:%s %r" % (p.relative_to(ROOT), ln, s[:90]))
    for p in js_files:
        body = strip_js_comments(p.read_text(encoding="utf-8"))
        for m in DRIVE_PATH.finditer(body):
            ln = body.count("\n", 0, m.start()) + 1
            seg = body.splitlines()[ln - 1][:120]
            drive_hits.append("%s:%s %s" % (p.relative_to(ROOT), ln, seg))
        for m in USER_PATH.finditer(body):
            ln = body.count("\n", 0, m.start()) + 1
            drive_hits.append("%s:%s /Users/..." % (p.relative_to(ROOT), ln))

    check("运行时源码无带盘符绝对路径 / /Users/ 字面量（%d py + %d js/vue）" % (len(py_files), len(js_files)),
          not drive_hits, "; ".join(drive_hits[:6]))

    # 任何源码（含注释/docstring）不得出现本机私有路径
    private_hits = []
    for p in py_files + js_files + [ROOT / "scripts" / "nf_api_domains" / "__init__.py"]:
        if not p.is_file():
            continue
        for i, line in enumerate(p.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            # 公开仓库地址里的 GitHub 用户名不是本机路径 —— 不误报
            scan = line.replace("github.com/MUYU46548", "github.com/<public-owner>")
            if PRIVATE_PATH.search(scan):
                private_hits.append("%s:%s %s" % (p.relative_to(ROOT), i, line.strip()[:100]))
    check("源码（含注释）无本机私有路径字样（真实用户名 / 仓库名 / 盘符代码目录）",
          not private_hits, "; ".join(private_hits[:6]))

    # 探测模块确实被接入（不是只加了文件）
    main_js = (ROOT / "console" / "main" / "index.js").read_text(encoding="utf-8")
    check("主进程接入 appProbe.probeConnectTargets", "probeConnectTargets" in main_js, "")
    check("agent-connect 找不到时返回未检测到（detected: false）",
          "detected: false" in main_js and "未检测到" in main_js, "")
    diag = (ROOT / "scripts" / "nf_api_domains" / "dsh_diag.py").read_text(encoding="utf-8")
    check("DSH 诊断接入 app_probe.dsh_asar_candidates", "dsh_asar_candidates" in diag, "")
    client = (ROOT / "scripts" / "utils" / "dsh_client.py").read_text(encoding="utf-8")
    check("DSH CLI 定位接入 app_probe.dsh_cli_candidates", "dsh_cli_candidates" in client, "")

    print("-" * 60)
    print("通过 %d / 失败 %d" % (len(PASS), len(FAIL)))
    if FAIL:
        print("失败：" + "、".join(FAIL))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
