# -*- coding: utf-8 -*-
"""设定库绑定 + 从库同步（2026-12-06，作者口径“换书不用重新导设定”）。

## 为什么有这个测试

`merge_setting_from_vault` 早就存在（2026-10-20），但**只有 CLI 一条路**：设定页
看不到“绑定的库”，界面上也没有同步按钮；新建书/换书更不会从库里带设定。作者
的要求是三句人话：

1. 设定页顶部显示“绑定的设定库：路径”，带“换库”；
2. “从库同步（合并）”：缺的补、有的不动、冲突只报，`timeline/plot_fragments` 永远不动；
3. 换书/新建书时给一个“从设定库带入设定”的勾选（默认开）。

本文件钉后端三件最要紧的事（界面由 e2e 截图验）：

- **S1 未绑库** → 400 且原话告诉用户去哪绑（不是 500 / 不是“库是空的”）；
- **S2 合并语义**：新增 / 补空 / 冲突只报 / locked 不碰 / 剧情碎片与时间线一字不动 /
  备份落在**设定集同目录**（`--root` 场景不按进程 cwd）；
- **S3 幂等**：同一次同步跑两遍不重复追加；
- **S4 新建书带设定**：勾了 `import_vault` 的新书 setting.json 有库条目；没勾的没有；
- **S5 换书带设定**：恢复一本空书时勾 `import_vault` → 工作区从库里生出一份设定集。

用法：python tests/http/test_setting_vault_sync_http.py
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
import urllib.request
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = Path(__file__).resolve().parents[2]
PY = sys.executable
PASS, FAIL = [], []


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


def req(base, method, path, body=None, timeout=60):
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
    """临时根强制标准模式：真实 system.yaml 的 agent_mode=true 会让
    /project/create、/project/restore 对无 GUI token 的测试请求 403。"""
    p = Path(system_yaml)
    if not p.exists():
        return
    lines = p.read_text(encoding="utf-8").splitlines()
    out, replaced = [], False
    for ln in lines:
        if ln.strip().startswith("agent_mode:"):
            indent = ln[:len(ln) - len(ln.lstrip())]
            out.append(indent + "agent_mode: false   # 测试环境强制标准模式")
            replaced = True
        else:
            out.append(ln)
    if replaced:
        p.write_text("\n".join(out) + "\n", encoding="utf-8")


PROJECT_YAML = """# 项目信息（注释必须活下来）

book:
  name: "原书"          # 书名
  genre: "奇幻"
  chapters: 3

materials:
  dir: "materials/raw"
  use_scraps: true
"""

SETTING = {
    "characters": [
        # 同名且 snippet 已存在 → 与库里的说法不同 → 只记冲突，不改
        {"name": "苏芷", "role": "档案室整理员", "snippet": "素材归并版：管旧档",
         "source": "materials/raw/苏芷.md"},
        # 同名但 snippet 空着 → 由库补
        {"name": "周砚清", "role": "", "snippet": "", "source": "materials/raw/周.md"},
        # locked → 完全不碰
        {"name": "老赵", "role": "巡夜人", "snippet": "", "locked": True,
         "source": "materials/raw/老赵.md"},
    ],
    "world": {"locations": [{"name": "河口三区", "snippet": "旧库房所在"}],
              "factions": [], "concepts": []},
    # 书级数据：合并后必须一字不动
    "plot_fragments": [{"id": "f1", "summary": "怀表的来历没有交代"}],
    "timeline": [{"event": "某年冬，封锁开始", "year": 930}],
    "meta": {"source": "stage1"},
}


def write_md(path: Path, name: str, desc: str, type_="", locked=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    fm = ["---", "name: %s" % name]
    if desc:
        fm.append("description: %s" % desc)
    if type_:
        fm.append("type: %s" % type_)
    if locked:
        fm.append("locked: true")
    fm.append("---")
    path.write_text("\n".join(fm) + "\n\n" + desc + "\n", encoding="utf-8")


def build_project():
    tmp = Path(os.path.realpath(tempfile.mkdtemp(prefix="nf_vaultsync_")))
    shutil.copytree(ROOT / "scripts", tmp / "scripts",
                    ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(ROOT / "config", tmp / "config",
                    ignore=shutil.ignore_patterns("history"))
    for d in ("data/state", "data/setting", "materials/raw", "prompts"):
        (tmp / d).mkdir(parents=True, exist_ok=True)
    (tmp / "config" / "project.yaml").write_text(PROJECT_YAML, encoding="utf-8")
    force_agent_mode_off(tmp / "config" / "system.yaml")
    # 基线清空库路径（仓库里的 system.yaml 可能带着开发机的路径）
    import re
    sy = tmp / "config" / "system.yaml"
    txt = sy.read_text(encoding="utf-8")
    txt = re.sub(r'(?m)^(\s*vault_path:\s*).*$', r'\1""', txt, count=1)
    sy.write_text(txt, encoding="utf-8")
    (tmp / "data" / "setting" / "setting.json").write_text(
        json.dumps(SETTING, ensure_ascii=False, indent=2), encoding="utf-8")
    return tmp


def make_vault(base):
    """一个最小库：人物 / 地点。目录名由调用方点选（不内置任何假设）。"""
    write_md(base / "人物" / "苏芷.md", "苏芷", "设定库版本：管旧档，记得每一道封条")
    write_md(base / "人物" / "周砚清.md", "周砚清", "巡夜人，认得北门的锁")
    write_md(base / "人物" / "阿岚.md", "阿岚", "码头记账的年轻人")
    write_md(base / "人物" / "老赵.md", "老赵", "库里写他是多疑的人", locked=True)
    write_md(base / "地点" / "旧码头.md", "旧码头", "涨潮时淹掉半截", type_="地点")
    (base / ".obsidian").mkdir(exist_ok=True)
    return base


def main():
    tmp = build_project()
    vault = make_vault(Path(os.path.realpath(tempfile.mkdtemp(prefix="nf_vaultsrc_"))))
    port = free_port(8970)
    base = "http://127.0.0.1:%d" % port
    proc = None
    try:
        env = dict(os.environ)
        env["NF_LICENSE_ACK"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        proc = subprocess.Popen(
            [PY, str(ROOT / "scripts" / "nf_api.py"), "--port", str(port),
             "--root", str(tmp), "--allow-fake"],
            cwd=str(tmp), env=env,
            stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
        ready = False
        for _ in range(80):
            try:
                if req(base, "GET", "/health")[0] == 200:
                    ready = True
                    break
            except Exception:                                # noqa: BLE001
                time.sleep(0.4)
        check("nf_api 起来了", ready)
        if not ready:
            return 1

        setting_path = tmp / "data" / "setting" / "setting.json"

        print("\n【S1】未绑库：400 + 原话指路（不是 500、不是“库是空的”）")
        code, d = req(base, "POST", "/setting/vault_merge", {})
        check("未绑库 → 400", code == 400, (code, d))
        check("错误话术指名去哪绑", "绑定设定库" in (d.get("error") or "")
              and "设置" in (d.get("error") or ""), d.get("error"))
        check("没有偷偷改设定集（原文件一字未动）",
              json.loads(setting_path.read_text(encoding="utf-8")) == SETTING)

        print("\n【S2】绑库后同步：缺的补、有值不动、冲突只报、时间线/伏笔不动")
        code, d = req(base, "POST", "/config/vault", {"path": str(vault)})
        check("绑库 200", code == 200 and d.get("ok") is True, d)
        code, d = req(base, "POST", "/config/vault_dirs",
                      {"characters": "人物", "locations": "地点"})
        check("点选五类目录 200", code == 200 and d.get("ok") is True, d)

        code, d = req(base, "POST", "/setting/vault_merge", {})
        check("同步 200", code == 200 and d.get("ok") is True, (code, d))
        check("新增 2 条（角色阿岚 + 地点旧码头；统计含世界观条目）",
              d.get("added_count") == 2
              and set(d.get("added") or []) == {"阿岚", "旧码头"}, d.get("added"))
        check("补空处数 ≥ 1（周砚清 snippet）", d.get("filled_count") >= 1, d.get("filled"))
        check("locked 跳过被回报（老赵）", "老赵" in (d.get("skipped_locked") or []),
              d.get("skipped_locked"))
        check("冲突被记账、不自动改（苏芷 snippet 两说）",
              any(c.get("name") == "苏芷" and c.get("field") == "snippet"
                  for c in (d.get("conflicts") or [])), d.get("conflicts"))

        data = json.loads(setting_path.read_text(encoding="utf-8"))
        names = [c.get("name") for c in data.get("characters") or []]
        by = {c.get("name"): c for c in data.get("characters") or []}
        check("阿岚被追加", "阿岚" in names, names)
        check("阿岚带来源（source=vault）+ 出处 path",
              by.get("阿岚", {}).get("source") == "vault"
              and by.get("阿岚", {}).get("path"), by.get("阿岚"))
        check("周砚清的空 snippet 被库补上",
              "巡夜人" in (by.get("周砚清", {}).get("snippet") or ""), by.get("周砚清"))
        check("苏芷已有的 snippet **不被覆盖**",
              by.get("苏芷", {}).get("snippet") == "素材归并版：管旧档", by.get("苏芷"))
        check("locked 的老赵**完全不碰**（snippet 仍空）",
              not (by.get("老赵", {}).get("snippet") or ""), by.get("老赵"))
        check("同名条目**不被写入扫描层字段**（vault / vault_path 不进定稿）",
              all("vault" not in (it or {}) and "vault_path" not in (it or {})
                  for it in (data.get("characters") or [])),
              [it.get("name") for it in (data.get("characters") or [])
               if "vault" in it or "vault_path" in it])
        check("地点被追加（旧码头）",
              any(w.get("name") == "旧码头" for w in (data.get("world") or {}).get("locations") or []),
              (data.get("world") or {}).get("locations"))
        check("原有地点仍在（河口三区）",
              any(w.get("name") == "河口三区"
                  for w in (data.get("world") or {}).get("locations") or []),
              (data.get("world") or {}).get("locations"))
        check("剧情碎片**一字不动**", data.get("plot_fragments") == SETTING["plot_fragments"],
              data.get("plot_fragments"))
        check("时间线**一字不动**", data.get("timeline") == SETTING["timeline"],
              data.get("timeline"))
        check("meta 记下合并模式", data.get("meta", {}).get("last_merge_mode") == "merge",
              data.get("meta"))
        hist = sorted((tmp / "data" / "setting" / "history").glob("setting_v*.json"))
        check("备份落在**设定集同目录**的 history/（--root 下不落进程 cwd）", bool(hist), hist)
        check("vault_conflicts.json 落盘", (tmp / "data" / "setting"
                                        / "vault_conflicts.json").is_file())
        check("**库本体一个文件都没被写**（只读红线）",
              sorted(x.name for x in vault.iterdir()) == sorted(
                  [".obsidian", "人物", "地点"]), sorted(x.name for x in vault.iterdir()))

        print("\n【S3】幂等：再同步一次不重复追加")
        code, d2 = req(base, "POST", "/setting/vault_merge", {})
        check("第二次同步 200", code == 200 and d2.get("ok") is True, (code, d2))
        check("第二次不再新增", d2.get("added_count") == 0, d2.get("added"))
        data2 = json.loads(setting_path.read_text(encoding="utf-8"))
        check("角色总数不变", len(data2.get("characters") or []) == len(names), names)

        print("\n【S4】新建书：勾了带入 → 有库设定；没勾 → 没有")
        code, d = req(base, "POST", "/project/create", {
            "name": "带入验收书", "genre": "奇幻", "chapters": 3,
            "archive_current": True, "import_vault": True})
        check("新建（带设定）200", code == 200 and d.get("ok") is True, (code, d))
        check("回执明说从设定库带入", "从设定库带入" in (d.get("message") or ""),
              d.get("message"))
        import re as _re
        pj = (tmp / "config" / "project.yaml").read_text(encoding="utf-8")
        check("project.yaml 书名已写",
              bool(_re.search(r'name:\s*"?带入验收书', pj)), pj[:160])
        check("新书 setting.json 由库生成", setting_path.is_file())
        nd = (json.loads(setting_path.read_text(encoding="utf-8"))
              if setting_path.is_file() else {})
        nnames = [c.get("name") for c in nd.get("characters") or []]
        check("新书设定里含库条目（阿岚 / 苏芷）",
              "阿岚" in nnames and "苏芷" in nnames, nnames)
        check("新书设定里剧情碎片/时间线为空（库不写书级数据）",
              nd.get("plot_fragments") == [] and nd.get("timeline") == [], nd.get("meta"))

        code, d = req(base, "POST", "/project/create", {
            "name": "不带入验收书", "genre": "奇幻", "chapters": 3,
            "archive_current": True, "import_vault": False})
        check("新建（不带设定）200", code == 200 and d.get("ok") is True, (code, d))
        check("没勾就不生成 setting.json（没有偷偷带）", not setting_path.is_file(),
              setting_path)

        print("\n【S5】换书：恢复一本空书时勾“带入” → 从库补出设定集")
        code, d = req(base, "POST", "/project/archive",
                      {"name": "不带入验收书", "yes": True})
        check("先把空书归档 200", code == 200 and d.get("ok") is True, (code, d))
        code, d = req(base, "POST", "/project/restore", {
            "name": "不带入验收书", "yes": True, "import_vault": True})
        check("恢复（带设定）200", code == 200 and d.get("ok") is True, (code, d))
        check("回执明说从设定库带入", "从设定库带入" in (d.get("message") or ""),
              d.get("message"))
        check("恢复后的书有了 setting.json", setting_path.is_file())
        rd = (json.loads(setting_path.read_text(encoding="utf-8"))
              if setting_path.is_file() else {})
        check("恢复后的设定含库条目（阿岚）",
              any(c.get("name") == "阿岚" for c in rd.get("characters") or []),
              [c.get("name") for c in rd.get("characters") or []])

        print("\n【S6】路由登记 + Agent 边界")
        sys.path.insert(0, str(ROOT / "scripts"))
        from nf_api_domains import project as PR
        routes = {(m, p) for m, p, _ in PR.ROUTES}
        check("POST /setting/vault_merge 在域路由表里",
              ("POST", "/setting/vault_merge") in routes)
        from utils import agent_guard as AG
        check("同步**不**是 Agent 禁用项（创作决策，不是审批/止烧）",
              "/setting/vault_merge" not in AG.FORBIDDEN_IN_AGENT_MODE)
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
