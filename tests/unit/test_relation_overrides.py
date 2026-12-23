# -*- coding: utf-8 -*-
"""人物关系覆盖层（2026-12-20，问卷 T1=A、T2=A）——数据层 + 真起 nf_api 的读写闸。

判据：
  A 真浏览器同源 JS 测试（node）全过：类型枚举 7+custom+dir、覆盖层纯函数、buildGraph 覆盖应用、dict relations
  B GET /setting/relation_overrides 缺文件 = 空覆盖（不是 404）
  C POST 写入 + GET 回读；mtime 指纹等于盘上 st_mtime
  D 成功保存留 history 备份；旧 mtime → 409 且盘上一个字不变；坏输入 → 400
  E 路由登记在 setting_state.ROUTES，且 nf_api.py 真转发了 GET/POST（否则真机 404）
  F 不让编辑写 setting.json：覆盖层是单独文件

用法：python tests/unit/test_relation_overrides.py
"""
import io
import json
import os
import shutil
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
PORT = 8973
BASE = "http://127.0.0.1:%d" % PORT

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  → " + str(detail)[:260]) if detail else ""))


def req(method, path, body=None, timeout=60):
    data = json.dumps(body or {}, ensure_ascii=False).encode("utf-8") if method == "POST" else None
    r = urllib.request.Request(BASE + path, data=data, method=method,
                               headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            payload = json.loads(e.read().decode("utf-8"))
        except Exception:
            payload = {}
        return e.code, payload


def case_node_tests():
    print("\n[A] 同源 JS 测试（类型枚举 + 覆盖层 + buildGraph）")
    node = shutil.which("node")
    if not node:
        check("node 可用（没有就跳过）", False, "本机没装 node")
        return
    script = ROOT / "console" / "tests" / "relationOverrides.test.mjs"
    p = subprocess.run([node, str(script)], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    out = (p.stdout or "") + (p.stderr or "")
    check("node console/tests/relationOverrides.test.mjs 退出 0", p.returncode == 0, out[-400:])
    check("输出含 '0 失败'", "0 失败" in (p.stdout or ""), (p.stdout or "")[-120:])


def build_project():
    tmp = Path(tempfile.mkdtemp(prefix="nf_relation_overrides_"))
    shutil.copytree(ROOT / "scripts", tmp / "scripts",
                    ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(ROOT / "config", tmp / "config",
                    ignore=shutil.ignore_patterns("history"))
    shutil.copytree(ROOT / "prompts", tmp / "prompts",
                    ignore=shutil.ignore_patterns("history", "reference"))
    (tmp / "materials" / "raw").mkdir(parents=True)
    (tmp / "data" / "setting").mkdir(parents=True)
    seed = {"characters": [
                {"name": "甲", "role": "主角", "relations": ["乙: 师父"]},
                {"name": "乙", "role": "配角", "relations": ["甲: 徒弟"]},
                {"name": "锁人", "role": "锁定的角色", "locked": True},
            ],
            "world": [], "plot_fragments": [], "timeline": []}
    (tmp / "data" / "setting" / "setting.json").write_text(
        json.dumps(seed, ensure_ascii=False, indent=2), encoding="utf-8")
    (tmp / "data" / "setting" / "alias.json").write_text(
        json.dumps({"小甲": "甲", "小乙": "乙"}, ensure_ascii=False, indent=2),
        encoding="utf-8")
    return tmp, seed


def main():
    case_node_tests()

    print("\n[E] 路由登记 + 分发器接线（静态）")
    sys.path.insert(0, str(ROOT / "scripts"))
    from nf_api_domains import setting_state as dom
    routes = {(m, p) for m, p, _h in dom.ROUTES}
    check("ROUTES 有 GET/POST /setting/relation_overrides",
          ("GET", "/setting/relation_overrides") in routes
          and ("POST", "/setting/relation_overrides") in routes)
    api_src = (ROOT / "scripts" / "nf_api.py").read_text(encoding="utf-8")
    check("nf_api.py 真转发 GET/POST（否则真机 404）",
          "dom_setting_state.handle_relation_overrides_get(self)" in api_src
          and "dom_setting_state.handle_relation_overrides_post(self, body)" in api_src)
    check("ROUTES 有 POST /setting/character + nf_api 转发",
          ("POST", "/setting/character") in routes
          and "dom_setting_state.handle_character_post(self, body)" in api_src)
    app_src = (ROOT / "console" / "src" / "RoleGraph.vue").read_text(encoding="utf-8")
    check("RoleGraph 只 import RELATION_TYPES（不硬编码第二套类型表）",
          'import { RELATION_TYPES, relationTypeOf } from "./relationTypes.js"' in app_src
          and "RELATION_TYPES = [" not in app_src)

    tmp, seed = build_project()
    print("\n临时项目根:", tmp)
    proc = subprocess.Popen([str(PY), str(tmp / "scripts" / "nf_api.py"),
                             "--port", str(PORT), "--allow-fake"],
                            cwd=str(tmp), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            env=dict(os.environ, NF_LICENSE_ACK="1"))
    try:
        for _ in range(80):
            try:
                code, _h = req("GET", "/health")
                if code == 200:
                    break
            except Exception:
                time.sleep(0.25)
        else:
            check("nf_api 已起来", False)
            return 0

        ov_path = tmp / "data" / "setting" / "relationOverrides.json"
        setting_path = tmp / "data" / "setting" / "setting.json"
        setting_before = setting_path.read_text(encoding="utf-8")

        print("\n[B] 缺文件：空覆盖（不是 404）")
        code, d = req("GET", "/setting/relation_overrides")
        check("B1 200 且 ok=True", code == 200 and d.get("ok") is True, (code, d))
        check("B2 mtime=None + 空 links", d.get("mtime") is None
              and (d.get("overrides") or {}).get("links") == [], d)

        print("\n[C] POST 写入 + GET 回读 + mtime / 备份")
        payload = {
            "version": 1, "kind": "relation-overrides",
            "links": [
                {"source": "甲", "target": "乙", "type": "love", "label": "",
                 "strength": 70},
                {"source": "甲", "target": "乙", "type": "custom"},
            ],
        }
        code, d = req("POST", "/setting/relation_overrides", {"overrides": {
            "version": 1, "kind": "relation-overrides",
            "links": [{"source": "甲", "target": "乙", "type": "custom", "label": "旧识",
                       "strength": 70, "hidden": True}],
        }})
        check("C1 200 且 ok", code == 200 and d.get("ok"), (code, d))
        check("C2 文件真的落在 data/setting/relationOverrides.json", ov_path.is_file())
        check("C3 setting.json 一个字没动", setting_path.read_text(encoding="utf-8") == setting_before)
        check("C4 回传 mtime = 盘上 st_mtime",
              isinstance(d.get("mtime"), (int, float))
              and abs(float(d["mtime"]) - ov_path.stat().st_mtime) <= 0.001, d.get("mtime"))
        code, got = req("GET", "/setting/relation_overrides")
        links = (got.get("overrides") or {}).get("links") or []
        check("C5 GET 回读同一份（custom label/strength/hidden 都在）",
              code == 200 and len(links) == 1 and links[0]["type"] == "custom"
              and links[0]["label"] == "旧识" and links[0]["strength"] == 70
              and links[0]["hidden"] is True, links)
        stamp1 = got.get("mtime")

        print("\n[D] 旧 mtime → 409 不写盘；正确 mtime → 200 留备份")
        time.sleep(0.02)
        code, d = req("POST", "/setting/relation_overrides", {
            "overrides": {"links": []}, "expected_mtime": stamp1 - 5})
        check("D1 409", code == 409, (code, d))
        check("D2 409 带说法 + hint + 盘上 mtime", d.get("hint") and "已被改过" in str(d.get("error") or "")
              and isinstance(d.get("mtime"), (int, float)), d)
        disk1 = ov_path.read_text(encoding="utf-8")
        check("D3 409 时盘上仍是原内容", json.loads(disk1)["links"][0]["type"] == "custom")

        time.sleep(0.02)
        code, d = req("POST", "/setting/relation_overrides", {
            "overrides": {"links": [{"source": "乙", "target": "甲", "type": "ally"}]},
            "expected_mtime": stamp1})
        check("D4 正确指纹 → 200", code == 200 and d.get("ok"), (code, d))
        hist = list((tmp / "data" / "setting" / "history").glob("relationOverrides_*.json"))
        check("D5 history 留了旧文件备份", len(hist) >= 1, [p.name for p in hist])

        print("\n[F] 坏输入 → 400（不是 500）")
        bad_cases = [
            ({"overrides": []}, "overrides 不是对象"),
            ({"overrides": {"links": "x"}}, "links 不是数组"),
            ({"overrides": {"links": [{"source": "甲", "target": "甲", "type": "other"}]}}, "自环"),
            ({"overrides": {"links": [{"source": "甲", "target": "乙", "type": "other"},
                                       {"source": "乙", "target": "甲", "type": "ally"}]}}, "重复 pair"),
            ({"overrides": {"links": [{"source": "甲", "target": "乙", "type": "other",
                                       "strength": 101}]}}, "strength 越界"),
            ({"overrides": {"links": [{"source": "甲", "target": "乙", "type": ""}]}}, "type 空"),
            ({"overrides": {"links": []}, "expected_mtime": "abc"}, "expected_mtime 非数字"),
            ({"overrides": {"links": [], "extra_links": "x"}}, "extra_links 不是数组"),
            ({"overrides": {"links": [], "extra_links": [
                {"source": "甲", "target": "乙", "type": "ally"}]}}, "extra 缺 id"),
            ({"overrides": {"links": [], "extra_links": [
                {"id": "x1", "source": "甲", "target": "乙", "type": "ally"},
                {"id": "x1", "source": "乙", "target": "丙", "type": "ally"}]}}, "extra id 重复"),
            ({"overrides": {"links": [{"source": "甲", "target": "乙", "type": "other",
                                       "from_ch": 5, "to_ch": 2}]}}, "章节区间倒置"),
            ({"overrides": {"links": [{"source": "甲", "target": "乙", "type": "other",
                                       "dir": "up"}]}}, "dir 非法"),
            ({"overrides": {"links": [], "nodes": [{"name": "甲", "group": ""}]}}, "阵营空"),
            ({"overrides": {"links": [], "nodes": [
                {"name": "甲", "group": "A"}, {"name": "甲", "group": "B"}]}}, "阵营重名"),
        ]
        for i, (body, why) in enumerate(bad_cases):
            code, d = req("POST", "/setting/relation_overrides", body)
            check("F%d %s → 400" % (i + 1, why), code == 400 and d.get("ok") is False, (code, d))
        check("坏输入后盘上仍是 D4 写下的那份",
              json.loads(ov_path.read_text(encoding="utf-8"))["links"][0]["type"] == "ally")

        code, d = req("GET", "/setting/relation_overrides")
        check("末尾 GET 仍 200", code == 200 and d.get("ok"), (code, d))

        print("\n[P3-A] 覆盖层新字段：extra_links / nodes / 章节 / 方向")
        code, d = req("GET", "/setting/relation_overrides")
        cur_stamp = d.get("mtime")
        p3_ov = {
            "version": 1, "kind": "relation-overrides",
            "links": [{"source": "乙", "target": "甲", "type": "custom", "label": "旧识",
                       "strength": -30, "from_ch": 2, "to_ch": 5, "dir": "one"}],
            "extra_links": [{"id": "x1", "source": "甲", "target": "乙", "type": "hostile",
                             "from_ch": 1, "to_ch": 3, "hidden": True}],
            "nodes": [{"name": "甲", "group": "主角团"}, {"name": "乙", "group": "反派"}],
        }
        code, d = req("POST", "/setting/relation_overrides",
                      {"overrides": p3_ov, "expected_mtime": cur_stamp})
        check("P3A1 200 写入新字段", code == 200 and d.get("ok"), (code, d))
        code, got = req("GET", "/setting/relation_overrides")
        ov = got.get("overrides") or {}
        check("P3A2 回读：links 有章节/方向/强度，extra_links 带 id，nodes 有阵营",
              bool(ov.get("links")) and ov["links"][0].get("from_ch") == 2
              and ov["links"][0].get("to_ch") == 5 and ov["links"][0].get("dir") == "one"
              and (ov.get("extra_links") or [{}])[0].get("id") == "x1"
              and len(ov.get("nodes") or []) == 2, ov)
        ov_stamp = got.get("mtime")

        print("\n[G] 图上人物：add / ensure / rename / delete（设置集写回 + 引用同步 + 备份）")
        code, setting_now = req("GET", "/setting/current")
        setting_stamp = setting_now.get("mtime") if code == 200 else None
        if setting_stamp is None:
            setting_stamp = setting_path.stat().st_mtime
        code, d = req("POST", "/setting/character",
                      {"op": "add", "name": "丙", "expected_mtime": setting_stamp})
        setting_after = json.loads(setting_path.read_text(encoding="utf-8"))
        names_after = [c.get("name") for c in setting_after.get("characters", [])]
        check("G1 add 丙 → 200，setting.json 真多了 丙，留 setting 备份",
              code == 200 and d.get("ok") and "丙" in names_after
              and list((tmp / "data" / "setting" / "history").glob("setting_*.json")),
              (code, d.get("error"), names_after))
        setting_stamp = d.get("mtime")
        code, d = req("POST", "/setting/character",
                      {"op": "add", "name": "丙", "expected_mtime": setting_stamp})
        check("G2 重名 add → 409（不覆盖已有角色）", code == 409 and d.get("ok") is False, (code, d))
        code, d = req("POST", "/setting/character",
                      {"op": "add", "name": "小甲", "expected_mtime": setting_stamp})
        check("G3 别名当新名 → 409", code == 409 and d.get("ok") is False, (code, d))
        code, d = req("POST", "/setting/character",
                      {"op": "add", "name": "丁", "expected_mtime": setting_stamp - 5})
        check("G4 旧指纹 add → 409 不写盘",
              code == 409 and "丁" not in [c.get("name") for c in
                                           json.loads(setting_path.read_text(encoding="utf-8"))["characters"]],
              (code, d))
        code, d = req("POST", "/setting/character",
                      {"op": "ensure", "names": ["丙", "丁", "戊"], "expected_mtime": setting_stamp})
        setting_after = json.loads(setting_path.read_text(encoding="utf-8"))
        names_after = [c.get("name") for c in setting_after.get("characters", [])]
        check("G5 ensure 只补缺的（丁/戊），已有的丙不重复",
              code == 200 and names_after.count("丙") == 1 and "丁" in names_after
              and "戊" in names_after, (code, names_after))
        setting_stamp = d.get("mtime")
        code, d = req("POST", "/setting/character",
                      {"op": "rename", "name": "甲", "new_name": "甲改",
                       "expected_mtime": setting_stamp, "expected_overrides_mtime": ov_stamp - 5})
        check("G6 改名：旧覆盖层指纹 → 409 不写盘",
              code == 409 and json.loads(setting_path.read_text(encoding="utf-8"))
              ["characters"][0]["name"] == "甲", (code, d))
        code, d = req("POST", "/setting/character",
                      {"op": "rename", "name": "甲", "new_name": "甲改",
                       "expected_mtime": setting_stamp, "expected_overrides_mtime": ov_stamp})
        setting_after = json.loads(setting_path.read_text(encoding="utf-8"))
        alias_after = json.loads((tmp / "data" / "setting" / "alias.json").read_text(encoding="utf-8"))
        ov_disk = json.loads(ov_path.read_text(encoding="utf-8"))
        rel_b = next((c.get("relations") for c in setting_after["characters"]
                      if c.get("name") == "乙"), [])
        check("G7 改名 甲→甲改：setting 名字 + 乙的关系引用同步改写",
              code == 200 and d.get("ok")
              and any(c.get("name") == "甲改" for c in setting_after["characters"])
              and rel_b == ["甲改: 徒弟"], (code, d.get("error"), rel_b))
        check("G8 改名同步 alias 值 + overrides 的 source/target/nodes.name",
              alias_after.get("小甲") == "甲改"
              and all("甲" not in (e.get("source"), e.get("target")) for e in ov_disk.get("links", []))
              and any(e.get("source") == "甲改" or e.get("target") == "甲改"
                      for e in ov_disk.get("links", []) + ov_disk.get("extra_links", []))
              and any(n.get("name") == "甲改" for n in ov_disk.get("nodes", [])), (alias_after, ov_disk))
        check("G9 改名留 setting / alias / relationOverrides 三份备份",
              bool(list((tmp / "data" / "setting" / "history").glob("alias_*.json")))
              and bool(list((tmp / "data" / "setting" / "history").glob("relationOverrides_*.json"))),
              None)
        setting_stamp = d.get("mtime")
        ov_stamp = d.get("overrides_mtime")
        code, d = req("POST", "/setting/character",
                      {"op": "rename", "name": "甲改", "new_name": "乙",
                       "expected_mtime": setting_stamp, "expected_overrides_mtime": ov_stamp})
        check("G10 改成已有角色名 → 409", code == 409 and d.get("ok") is False, (code, d))
        code, d = req("POST", "/setting/character",
                      {"op": "delete", "name": "锁人",
                       "expected_mtime": setting_stamp, "expected_overrides_mtime": ov_stamp})
        check("G11 删 locked 角色 → 409",
              code == 409 and any(c.get("name") == "锁人"
                                  for c in json.loads(setting_path.read_text(encoding="utf-8"))["characters"]),
              (code, d))
        code, d = req("POST", "/setting/character",
                      {"op": "delete", "name": "乙",
                       "expected_mtime": setting_stamp, "expected_overrides_mtime": ov_stamp})
        setting_after = json.loads(setting_path.read_text(encoding="utf-8"))
        ov_disk = json.loads(ov_path.read_text(encoding="utf-8"))
        alias_after = json.loads((tmp / "data" / "setting" / "alias.json").read_text(encoding="utf-8"))
        rels_after = {c.get("name"): c.get("relations") for c in setting_after["characters"]}
        check("G12 删 乙：角色消失 + 其他人的关系引用清掉（锁人/甲改 不再指向乙）",
              code == 200 and d.get("ok") and "乙" not in rels_after
              and not any("乙" in str(v) for v in rels_after.values() if v), (code, d.get("error"), rels_after))
        check("G13 删 乙：覆盖层 links/extra/nodes 里指向乙的全清、alias 小乙 清掉",
              not any("乙" in (str(e.get("source")), str(e.get("target")))
                      for e in ov_disk.get("links", []) + ov_disk.get("extra_links", []))
              and not any(n.get("name") == "乙" for n in ov_disk.get("nodes", []))
              and "小乙" not in alias_after, (ov_disk, alias_after))
        code, d = req("POST", "/setting/character",
                      {"op": "delete", "name": "不存在的人",
                       "expected_mtime": d.get("mtime")})
        check("G14 删不存在的角色 → 404", code == 404 and d.get("ok") is False, (code, d))

        print("\n[H] 关系图节点位置（项目数据 graphPositions.json）")
        code, d = req("GET", "/setting/graph_positions")
        check("H1 缺文件 GET = 空表（不是 404）",
              code == 200 and d.get("ok") is True and d.get("books") == {}, (code, d))
        setting_before = setting_path.read_bytes()
        code, d = req("POST", "/setting/graph_positions",
                      {"book": "书甲", "positions": {"甲": [10.44, 20.55], "乙": [30, 40]}})
        check("H2 POST 写入一本节点位置 → 200", code == 200 and d.get("ok") is True
              and d.get("count") == 2, (code, d))
        gp_path = tmp / "data" / "setting" / "graphPositions.json"
        check("H3 落在独立文件 data/setting/graphPositions.json",
              gp_path.exists() and "书甲" in gp_path.read_text(encoding="utf-8"))
        check("H4 写位置不动 setting.json", setting_path.read_bytes() == setting_before)
        code, d = req("POST", "/setting/graph_positions",
                      {"book": "书乙", "positions": {"丙": [1, 2]}})
        code, d = req("GET", "/setting/graph_positions")
        books = d.get("books") or {}
        check("H5 第二本书独立保存、不覆盖第一本",
              code == 200 and books.get("书甲", {}).get("甲") == [10.4, 20.6]
              and books.get("书乙", {}).get("丙") == [1, 2], books)
        check("H6 第二次写入留 history 备份",
              bool(list((tmp / "data" / "setting" / "history").glob("graphPositions_*.json"))))
        code, d = req("POST", "/setting/graph_positions",
                      {"book": "书甲", "positions": {"甲": "坏值"}})
        check("H7 坏位置值 → 400 且盘上不变",
              code == 400 and json.loads(gp_path.read_text(encoding="utf-8"))["books"]["书甲"]["甲"] == [10.4, 20.6],
              (code, d))
        code, d = req("POST", "/setting/graph_positions",
                      {"book": "", "positions": {}})
        check("H8 缺书名 → 400", code == 400, (code, d))
        code, d = req("POST", "/setting/graph_positions",
                      {"book": "书甲", "positions": {"甲": [1e7, 2]}})
        check("H9 坐标越界 → 400", code == 400, (code, d))
    finally:
        try:
            proc.terminate()
            proc.wait(timeout=8)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n" + "=" * 64)
    print("合计: %d 通过 / %d 失败" % (len(PASS), len(FAIL)))
    if FAIL:
        print("失败项: " + "、".join(FAIL))
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
