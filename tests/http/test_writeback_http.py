# -*- coding: utf-8 -*-
"""成品回写 HTTP 入口自检（2026-12-27）。

判三件事：
1. 入口接线：GET /writeback/* 只读可通；POST /writeback/create 走 FakeClient 出清单；
2. 两道人工闸：放行 / 改清单 / 改草稿 / 审核 / 新增修订建议对非 GUI 一律 403
   （光伪造 `X-Mofang-Source: gui` 头没有用 —— 要双因子）；花销端点对无授权 Agent 403；
3. 通过才落库内沙盒；配置的两个正典目录全程零写入。

用法：python tests/http/test_writeback_http.py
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
import urllib.parse
import urllib.request
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = Path(__file__).resolve().parents[2]
PY = sys.executable
PORT = 8974
BASE = "http://127.0.0.1:%d" % PORT
GUI_TOKEN = "test-gui-token-writeback"

sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests" / "fixtures"))

from writeback_fixture import (build_docx, build_templates, build_vault,  # noqa: E402
                               hash_tree, write_local_config)

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  → " + str(detail)[:260]) if detail else ""))


def req(method, path, body=None, timeout=60, gui=False, fake_gui_header=False):
    data = json.dumps(body or {}, ensure_ascii=False).encode("utf-8") if method == "POST" else None
    headers = {"Content-Type": "application/json"}
    if gui:
        headers["X-Mofang-Source"] = "gui"
        headers["X-Mofang-Token"] = GUI_TOKEN
    elif fake_gui_header:
        headers["X-Mofang-Source"] = "gui"      # 只有头、没有主进程令牌
    r = urllib.request.Request(BASE + path, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            payload = json.loads(e.read().decode("utf-8"))
        except Exception:  # noqa: BLE001
            payload = {}
        return e.code, payload
    except Exception as e:  # noqa: BLE001
        return -1, {"error": str(e)}


def build_project():
    tmp = Path(tempfile.mkdtemp(prefix="nf_writeback_http_"))
    shutil.copytree(ROOT / "scripts", tmp / "scripts",
                    ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(ROOT / "config", tmp / "config",
                    ignore=shutil.ignore_patterns("history"))
    shutil.copytree(ROOT / "prompts", tmp / "prompts",
                    ignore=shutil.ignore_patterns("history", "reference"))
    # 夹具：Word + 两份结构不同模板 + 最小库
    fixture = tmp / "fixture"
    fixture.mkdir()
    docx_path = build_docx(fixture / "无名的网格.docx")
    templates = build_templates(fixture / "templates")
    vault = build_vault(fixture / "vault")
    write_local_config(tmp)
    # 许可记录：本进程直接写（测试扮演用户同意）
    from utils import license as lic
    ok, res = lic.record(source="gui", root=tmp)
    if not ok:
        raise SystemExit("许可记录写入失败: %r" % (res,))
    return tmp, docx_path, templates, vault


def main():
    tmp, docx_path, templates, vault = build_project()
    before = hash_tree([vault / "canon-a", vault / "canon-b"])
    log = io.open(tmp / "nf_api.log", "w", encoding="utf-8")
    env = dict(os.environ)
    env.pop("NF_ROOT", None)
    env["PYTHONIOENCODING"] = "utf-8"
    env["NF_GUI_TOKEN"] = GUI_TOKEN
    env["NF_API_ALLOW_FAKE"] = "1"
    proc = subprocess.Popen(
        [str(PY), str(tmp / "scripts" / "nf_api.py"), "--port", str(PORT),
         "--root", str(tmp), "--allow-fake"],
        cwd=str(tmp), stdout=log, stderr=subprocess.STDOUT, env=env)
    try:
        for _ in range(60):
            time.sleep(0.5)
            try:
                if req("GET", "/health", timeout=3)[0] == 200:
                    break
            except Exception:  # noqa: BLE001
                pass
        else:
            print("服务未能启动，见 " + str(tmp / "nf_api.log"))
            return 1

        print("=== 1. 起步：状态只读可通、空态不报错 ===")
        code, d = req("GET", "/writeback/state")
        check("GET /writeback/state → 200", code == 200 and d.get("ok"), (code, d))
        check("没有批次时 batch=None、batches=[]",
              d.get("batch") is None and d.get("batches") == [], d.get("batches"))
        code, d = req("GET", "/writeback/queue")
        check("GET /writeback/queue 缺 batch → 400", code == 400, (code, d))

        print("\n=== 1b. 路径预检（GET /writeback/preview，只读不写盘）===")
        q = urllib.parse.urlencode({"docx_path": str(docx_path), "template_dir": str(templates),
                                    "vault": str(vault), "book_name": "雾港纪年"})
        code, d = req("GET", "/writeback/preview?" + q)
        check("全填预检 → 200，摊开 Word 章数 / 模板份数 / 库内词条数 / 沙盒落点",
              code == 200 and d.get("ok") and d.get("can_create") is True
              and d.get("docx", {}).get("chapters") and d["docx"].get("chars", 0) > 0
              and d.get("template_dir", {}).get("count") == 2
              and d.get("vault", {}).get("entries") == 3
              and d.get("sandbox", {}).get("ready") is True,
              (code, d.get("can_create"), d.get("problems")))
        check("预检只读：不产生 data/writeback",
              not (tmp / "data" / "writeback").exists())
        code, d = req("GET", "/writeback/preview")
        check("空参预检 → 200 且回本机默认（不冒充可起批）",
              code == 200 and d.get("ok") and d.get("can_create") is False
              and d.get("defaults", {}).get("canonical_dirs") == ["canon-a", "canon-b"]
              and d.get("defaults", {}).get("has_local_config") is True,
              d.get("defaults"))
        q2 = urllib.parse.urlencode({"docx_path": str(docx_path),
                                     "template_dir": str(tmp / "no_such_templates"),
                                     "vault": str(vault)})
        code, d = req("GET", "/writeback/preview?" + q2)
        check("坏模板目录预检 → can_create=false + template_dir block",
              code == 200 and d.get("ok") and d.get("can_create") is False
              and any(p.get("field") == "template_dir" and p.get("level") == "block"
                      for p in d.get("problems") or []),
              d.get("problems"))

        print("\n=== 2. 起批（GUI → 200 出清单；真实模式的花销闸在第 9 节另起服务验）===")
        body = {"docx_path": str(docx_path), "template_dir": str(templates),
                "vault": str(vault), "book_name": "雾港纪年"}
        code, d = req("POST", "/writeback/create", body, gui=True)
        check("GUI 起批 → 200", code == 200 and d.get("ok"), (code, d.get("error")))
        batch = d.get("batch") or {}
        batch_id = batch.get("batch_id") or ""
        items = batch.get("items") or []
        drafts_dir = tmp / "data" / "writeback" / batch_id / "drafts"
        drafts_before = list(drafts_dir.glob("*.md")) if drafts_dir.exists() else []
        check("起批出了清单、未放行、草稿 0 条",
              bool(batch_id) and batch.get("released") is False and len(items) >= 1
              and len(drafts_before) == 0,
              (batch_id, len(items), len(drafts_before)))
        check("清单每条带依据 / 库内判定 / 模板列",
              all(it.get("basis") for it in items)
              and all("library" in it for it in items)
              and all(it.get("template") for it in items),
              [(x.get("name"), x.get("template"), x.get("decision")) for x in items])
        item = items[0]
        item_id = item["id"]

        print("\n=== 3. 只读辅助接口（队列 / 库参考 / 搜索 / 页面 / 链接解析）===")
        code, d = req("GET", "/writeback/queue?batch=" + batch_id)
        check("GET /writeback/queue → 200 且返回条目", code == 200
              and len(d.get("items") or []) >= 1, (code, len(d.get("items") or [])))
        code, d = req("GET", "/writeback/vault/reference?batch=%s&item=%s" % (batch_id, item_id))
        check("GET /writeback/vault/reference → 200（同类别 + 索引页）",
              code == 200 and d.get("indexes") and isinstance(d.get("same_category"), list),
              (code, len(d.get("indexes") or [])))
        code, d = req("GET", "/writeback/vault/search?batch=%s&q=%s"
                      % (batch_id, urllib.parse.quote("塞尔")))
        check("GET /writeback/vault/search → 200 命中",
              code == 200 and any("塞尔·兰" in r.get("path", "") for r in d.get("results") or []),
              (code, len(d.get("results") or [])))
        rel_page = "canon-a/人物/塞尔·兰.md"
        code, d = req("GET", "/writeback/vault/page?batch=%s&path=%s"
                      % (batch_id, urllib.parse.quote(rel_page)))
        check("GET /writeback/vault/page → 200 读到原文",
              code == 200 and "塞尔·兰" in (d.get("content") or ""), (code, d.get("error")))
        code, d = req("GET", "/writeback/vault/page?batch=%s&path=%s"
                      % (batch_id, urllib.parse.quote("../config/system.yaml")))
        check("反例·库页路径越界 → 400", code == 400, (code, d.get("error")))
        code, d = req("GET", "/writeback/vault/resolve?batch=%s&target=%s"
                      % (batch_id, urllib.parse.quote("塞尔")))
        check("GET /writeback/vault/resolve 别名 → 200",
              code == 200 and d.get("path", "").endswith("塞尔·兰.md"), (code, d.get("error")))

        print("\n=== 4. 人工闸：非 GUI 一律 403（光伪造来源头也不行）===")
        code, d = req("POST", "/writeback/list/save",
                      {"batch_id": batch_id, "changes": [{"id": item_id, "template": "地点模板.md"}]})
        check("改清单 无 GUI → 403", code == 403, (code, d.get("error")))
        code, d = req("POST", "/writeback/list/save",
                      {"batch_id": batch_id, "changes": [{"id": item_id, "template": "地点模板.md"}]},
                      fake_gui_header=True)
        check("改清单 只有伪造头 → 仍 403", code == 403, (code, d.get("error")))
        code, d = req("POST", "/writeback/release", {"batch_id": batch_id})
        check("放行 无 GUI → 403", code == 403, (code, d.get("error")))
        code, d = req("POST", "/writeback/draft/save",
                      {"batch_id": batch_id, "item_id": item_id, "text": "x"})
        check("改草稿 无 GUI → 403", code == 403, (code, d.get("error")))
        code, d = req("POST", "/writeback/review",
                      {"batch_id": batch_id, "item_id": item_id, "action": "approve"})
        check("审核 无 GUI → 403", code == 403, (code, d.get("error")))
        code, d = req("POST", "/writeback/revision/add",
                      {"batch_id": batch_id, "target_file": rel_page, "before": "a",
                       "after": "b", "reason": "r", "source": "s"})
        check("新增修订建议 无 GUI → 403", code == 403, (code, d.get("error")))
        check("被拒后仍未放行 / 无草稿",
              not (tmp / "data" / "writeback" / batch_id / "drafts").exists()
              or not list((tmp / "data" / "writeback" / batch_id / "drafts").glob("*.md")))

        print("\n=== 5. GUI 改清单 → 放行 → 草稿（结构回检）===")
        code, d = req("POST", "/writeback/list/save",
                      {"batch_id": batch_id,
                       "changes": [{"id": item_id, "template": "地点模板.md"}]}, gui=True)
        check("GUI 改清单（换模板）→ 200", code == 200 and d.get("ok"), (code, d.get("error")))
        check("清单里模板已换",
              any(x["id"] == item_id and x["template"] == "地点模板.md"
                  for x in ((d.get("batch") or {}).get("items") or [])))
        code, d = req("POST", "/writeback/release", {"batch_id": batch_id}, gui=True)
        check("GUI 放行 → 200 且草稿 > 0", code == 200 and d.get("ok")
              and len([x for x in ((d.get("batch") or {}).get("items") or [])
                       if x.get("draft_rel")]) > 0, (code, d.get("error")))
        b_after = d.get("batch") or {}
        item_after = next(x for x in b_after.get("items", []) if x["id"] == item_id)
        check("草稿按新模板骨架生成（# 地点概述）",
              item_after.get("draft_text", "").startswith("---")
              and "# 地点概述" in item_after.get("draft_text", ""),
              item_after.get("draft_text", "")[:40])
        check("结构回检 ok 记在条上", (item_after.get("recheck") or {}).get("ok") is True,
              item_after.get("recheck"))

        print("\n=== 6. 改草稿：坏结构拒收、好改动 sha 变 → 回待审 ===")
        good_text = item_after.get("draft_text", "")
        code, d = req("POST", "/writeback/draft/save",
                      {"batch_id": batch_id, "item_id": item_id,
                       "text": good_text.replace("# 地点概述", "# 地点概览", 1)}, gui=True)
        check("结构回检不过 → 400 且不保存", code == 400 and "回检" in (d.get("error") or ""),
              (code, str(d.get("error"))[:80]))
        code, d = req("GET", "/writeback/queue?batch=" + batch_id)
        cur_item = next(x for x in d.get("items", []) if x["id"] == item_id)
        check("被拒后草稿原文没变", cur_item.get("draft_text") == good_text)
        code, d = req("POST", "/writeback/review",
                      {"batch_id": batch_id, "item_id": item_id, "action": "approve"}, gui=True)
        check("GUI 通过 → 200 approved", code == 200 and d.get("status") == "approved",
              (code, d.get("error")))
        sandbox_book = vault / "ai-sandbox" / "writeback" / "雾港纪年"
        target = sandbox_book / "词条" / (item_after["name"] + ".md")
        check("通过后沙盒出现词条文件", target.is_file(), str(target))
        check("沙盒清单落盘（清单.md / 清单.json）",
              (sandbox_book / "清单.md").is_file() and (sandbox_book / "清单.json").is_file())
        changed = good_text.replace(item_after["name"], item_after["name"] + "！", 1)
        code, d = req("POST", "/writeback/draft/save",
                      {"batch_id": batch_id, "item_id": item_id, "text": changed}, gui=True)
        check("改草稿一个字符 → 200 且自动回待审",
              code == 200 and d.get("status") == "pending", (code, d.get("status")))
        code, d = req("GET", "/writeback/queue?batch=" + batch_id)
        cur_item = next(x for x in d.get("items", []) if x["id"] == item_id)
        check("队列里状态 = 待审", cur_item.get("status") == "pending", cur_item.get("status"))

        print("\n=== 7. 修订建议（同队列；通过后只落沙盒）===")
        code, d = req("POST", "/writeback/revision/add",
                      {"batch_id": batch_id, "target_file": rel_page,
                       "before": "夏绾的旧友。", "after": "夏绾的旧友，守灯塔的人。",
                       "reason": "与正文冲突", "source": "第二章 白蚀 第 4 段"}, gui=True)
        check("GUI 新增修订建议 → 200", code == 200 and d.get("ok"), (code, d.get("error")))
        rid = (d.get("item") or {}).get("id")
        code, d2 = req("POST", "/writeback/review",
                       {"batch_id": batch_id, "item_id": rid, "action": "approve"}, gui=True)
        rv_path = sandbox_book / (d2.get("sandbox_path") or "")
        rv_text = rv_path.read_text(encoding="utf-8") if rv_path.is_file() else ""
        check("修订建议通过后落沙盒且五项齐全",
              code == 200 and rv_path.is_file()
              and all(k in rv_text for k in ("塞尔·兰.md", "夏绾的旧友。",
                                             "夏绾的旧友，守灯塔的人。", "与正文冲突",
                                             "第二章 白蚀 第 4 段")),
              (code, d2.get("sandbox_path")))

        print("\n=== 8. 库只读（整条 HTTP 流程前后 03/04 哈希一致）===")
        after = hash_tree([vault / "canon-a", vault / "canon-b"])
        check("两个正典目录哈希前后一致", before == after,
              sorted(set(before) ^ set(after))[:3])
        check("旧沙盒区没动", (vault / "ai-sandbox" / "old-zone" / "旧草稿.md")
              .read_text(encoding="utf-8") == "# 旧草稿\n\n不该被动到。\n")

        print("\n=== 9. 真实模式（非 fake）花销闸：无 GUI / 无授权 起批 → 403 ===")
        env2 = dict(env)
        env2.pop("NF_API_ALLOW_FAKE", None)
        log2 = io.open(tmp / "nf_api_real.log", "w", encoding="utf-8")
        proc2 = subprocess.Popen(
            [str(PY), str(tmp / "scripts" / "nf_api.py"), "--port", str(PORT + 1),
             "--root", str(tmp)],
            cwd=str(tmp), stdout=log2, stderr=subprocess.STDOUT, env=env2)
        try:
            base2 = "http://127.0.0.1:%d" % (PORT + 1)
            ok_up = False
            for _ in range(60):
                time.sleep(0.5)
                try:
                    with urllib.request.urlopen(base2 + "/health", timeout=3) as r:
                        if r.status == 200:
                            ok_up = True
                            break
                except Exception:  # noqa: BLE001
                    pass
            check("第二个服务（真实模式）起来了", ok_up)
            if ok_up:
                data = json.dumps(body, ensure_ascii=False).encode("utf-8")
                rq = urllib.request.Request(base2 + "/writeback/create", data=data,
                                            method="POST",
                                            headers={"Content-Type": "application/json"})
                try:
                    with urllib.request.urlopen(rq, timeout=30) as resp:
                        code9, d9 = resp.status, json.loads(resp.read().decode("utf-8"))
                except urllib.error.HTTPError as e:
                    code9, d9 = e.code, json.loads(e.read().decode("utf-8") or "{}")
                check("无 GUI / 无花销授权 起批 → 403（花销闸）",
                      code9 == 403 and d9.get("spend_blocked") is True,
                      (code9, d9.get("reason")))
                check("没有因为被拒而创建新批次",
                      len(list((tmp / "data" / "writeback").glob("wb-*"))) == 1,
                      len(list((tmp / "data" / "writeback").glob("wb-*"))))
        finally:
            try:
                proc2.terminate()
                proc2.wait(timeout=10)
            except Exception:  # noqa: BLE001
                proc2.kill()
            log2.close()
    finally:
        try:
            proc.terminate()
            proc.wait(timeout=10)
        except Exception:  # noqa: BLE001
            proc.kill()
        log.close()
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n" + "=" * 60)
    print("HTTP 成品回写：%d 通过 / %d 失败" % (len(PASS), len(FAIL)))
    if FAIL:
        print("失败项: " + ", ".join(FAIL))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
