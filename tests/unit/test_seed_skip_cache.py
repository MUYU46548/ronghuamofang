# -*- coding: utf-8 -*-
"""播种不许把编译缓存 / VCS 元数据拷进用户工作区（2026-11-29 真机发现）。

## 真机证据

两个归档工作区的 `state/factory_manifest.json` 里记着

    潮汐档案  files=310 → 其中 16 个是 scripts/**/__pycache__/*.pyc
    测试用书1104  files=447 → 其中 20 个是 *.pyc

这些是**编译缓存**：Python 版本一变（3.11 → 3.14）、源码一改就消失或重写。
后果有两个，都是真的：

1. **升级比对永远对不上** —— 拿 manifest 的 sha256 去核对盘上文件，pyc 那几条
   天天变，把真实漂移埋在噪声里；
2. **出厂清单变成噪声源** —— 用户想看清“哪些文件是机器发的”，得先学会过滤 pyc。

根因：`console/package.json` 的 `files` 已经排除了它们（`!**/__pycache__/**`），
但那是**打包时**的过滤。开发态下 `seedWorkspace` 的 payload 指向仓库 `scripts/`，
那里有 267 个 pyc，`copyMissingOnly` 逐目录递归时把它们一起抄进工作区，
再由 `listFilesUnder` 记进 manifest —— 全程没有任何一层拦。

## 判据（静态，零副作用）

- S1 存在统一的跳过名单（`SEED_SKIP_DIRS` / `SEED_SKIP_FILE_RE`）
- S2 **复制那一步**真的用了它（不只是记账时过滤）
- S3 **记账那一步**也真的用了它
- S4 名单覆盖 `__pycache__` 与 `.pyc`（这条是本次事故的直接对象）
- S5 名单还覆盖 `.git` / `node_modules`（同类风险，不要求它们曾发生过事故）

用法：python tests/unit/test_seed_skip_cache.py
"""
import io
import re
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[2]
MAIN_JS = ROOT / "console" / "main" / "index.js"
PKG = ROOT / "console" / "package.json"

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  -> " + str(detail)[:200]) if detail else ""))


def main():
    print("=== 播种跳过编译缓存（真机：manifest 里混进 16/20 个 pyc）===")
    if not MAIN_JS.is_file():
        check("console/main/index.js 可读", False, str(MAIN_JS))
        return 1
    src = MAIN_JS.read_text(encoding="utf-8")

    print("\n=== S1 统一跳过名单存在 ===")
    check("S1a 有 SEED_SKIP_DIRS", "SEED_SKIP_DIRS" in src)
    check("S1b 有 SEED_SKIP_FILE_RE", "SEED_SKIP_FILE_RE" in src)
    check("S1c 有判定函数 seedSkipDir/seedSkipFile",
          "function seedSkipDir" in src and "function seedSkipFile" in src)

    print("\n=== S2 复制那一步真的用了它 ===")
    # 定位 copyMissingOnly 函数体
    i = src.find("function copyMissingOnly(")
    j = src.find("\nfunction ", i + 10)
    body = src[i:j] if i >= 0 else ""
    check("S2a 找到 copyMissingOnly", bool(body), "len=%d" % len(body))
    check("S2b 复制循环里跳过目录", "seedSkipDir(ent.name)" in body)
    check("S2c 复制循环里跳过文件", "seedSkipFile(ent.name)" in body)

    print("\n=== S3 记账那一步也用了它 ===")
    i2 = src.find("function listFilesUnder(")
    j2 = src.find("\nfunction ", i2 + 10)
    body2 = src[i2:j2] if i2 >= 0 else ""
    check("S3a 找到 listFilesUnder", bool(body2), "len=%d" % len(body2))
    check("S3b 记账时跳过目录", "seedSkipDir(ent.name)" in body2)
    check("S3c 记账时跳过文件", "seedSkipFile(ent.name)" in body2)

    print("\n=== S4 名单覆盖本次事故的直接对象 ===")
    check("S4a 名单含 __pycache__", '"__pycache__"' in src)
    check("S4b 文件正则含 pyc", re.search(r"pyc", src) is not None)
    # 反向探针（真探针，2026-11-29 第一版写错了）：
    # 第一版写的是 `'"__pycache__"' not in tampered`，那在删掉之后**恒真** ——
    # 它证明的是“我删掉了”，不是“删掉之后判据会红”。真正要验的是：
    # **跳过名单的解析结果**在删掉那一项之后确实不再包含它。
    def _parsed_skip_dirs(text):
        m = re.search(r"const SEED_SKIP_DIRS = new Set\(\[(.*?)\]\)", text, re.S)
        if not m:
            return None
        return set(re.findall(r'"([^"]+)"', m.group(1)))

    base_dirs = _parsed_skip_dirs(src)
    check("S4c 能解析出跳过目录名单", base_dirs is not None and len(base_dirs) >= 4, base_dirs)
    tampered_dirs = _parsed_skip_dirs(src.replace('"__pycache__", ', "", 1))
    check("S4d 反向：从名单里删掉 __pycache__ 后，解析结果确实不再含它",
          base_dirs is not None and tampered_dirs is not None
          and "__pycache__" in base_dirs and "__pycache__" not in tampered_dirs,
          (sorted(base_dirs or []), sorted(tampered_dirs or [])))

    print("\n=== S5 同类风险也覆盖了 ===")
    for d in ("__pycache__", "node_modules", ".git"):
        check("S5 名单含 %s" % d, '"%s"' % d in src or "'%s'" % d in src)

    print("\n=== S6 打包侧仍然排除（两处都要，缺一处就漏）===")
    if PKG.is_file():
        pkg = PKG.read_text(encoding="utf-8")
        check("S6a package.json 排除 __pycache__", "__pycache__" in pkg)
        check("S6b package.json 排除 pyc", "*.pyc" in pkg)
    else:
        check("S6 package.json 可读", False, str(PKG))

    print("\n" + "=" * 62)
    print("合计: %d 通过 / %d 失败" % (len(PASS), len(FAIL)))
    if FAIL:
        print("未通过：" + "；".join(FAIL))
    print("=" * 62)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
