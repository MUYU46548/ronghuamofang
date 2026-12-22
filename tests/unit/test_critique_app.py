# -*- coding: utf-8 -*-
"""critique_app 单测：本地服务端的规则必须挡得住（前端绕不过）。

跑法：.venv/Scripts/python.exe -m unittest tests.unit.test_critique_app -v
"""
import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from utils import critique_app as APP  # noqa: E402
from utils import critique_map as CM  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="capp_"))
        self.srv = APP.make_server(self.tmp, 0)
        self.host, self.port = self.srv.server_address[:2]
        self.th = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.th.start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def req(self, path, body=None):
        url = "http://%s:%d%s" % (self.host, self.port, path)
        data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        r = urllib.request.Request(url, data=data,
                                   headers={"Content-Type": "application/json"},
                                   method="POST" if body is not None else "GET")
        try:
            with urllib.request.urlopen(r, timeout=5) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode("utf-8"))

    def add_issue(self, text="这处不对", **kw):
        body = {"text": text, "depth": kw.pop("depth", "surface"), "scope": kw.pop("scope", "book")}
        body.update(kw)
        code, j = self.req("/api/issue", body)
        self.assertEqual(code, 200, j)
        return j["id"]

    def add_pos(self, issue, text="某个写法"):
        code, j = self.req("/api/position", {"issue": issue, "text": text})
        self.assertEqual(code, 200, j)
        return j["id"]


class TestPageAndMap(Base):
    def test_page_served(self):
        url = "http://%s:%d/" % (self.host, self.port)
        with urllib.request.urlopen(url, timeout=5) as r:
            html = r.read().decode("utf-8")
        self.assertIn("批评账", html)
        self.assertIn("/api/map", html)
        self.assertNotIn("这是证据，不是结论", html, "AI 腔文案不能再出现")

    def test_issue_carries_book(self):
        d = self.tmp / "data" / "books" / "甲书" / "chapters" / "raw"
        d.mkdir(parents=True)
        (d / "01.md").write_text("正文", encoding="utf-8")
        self.req("/api/issue", {"text": "某处", "scope": "chapter", "chapter": 1,
                               "book": "甲书", "depth": "surface"})
        _, j = self.req("/api/map")
        self.assertEqual(j["issues"][0]["book"], "甲书")
        self.assertEqual(j["issues"][0]["chapter"], 1)

    def test_drift_rows_carry_issue(self):
        iid = self.add_issue("这处不对", chapter=1, scope="chapter", quote="一句正文里没有的话")
        pos = self.add_pos(iid)
        code, j = self.req("/api/verify")
        self.assertEqual(code, 200)
        self.assertEqual(j["checked"], 1)
        self.assertEqual(j["missing"][0]["issue"], iid)
        self.assertEqual(j["missing"][0]["position"], pos)

    def test_chapters_endpoint(self):
        d = self.tmp / "data" / "books" / "甲书" / "chapters" / "raw"
        d.mkdir(parents=True)
        (d / "01.md").write_text("正文", encoding="utf-8")
        code, j = self.req("/api/chapters")
        self.assertEqual(code, 200)
        self.assertEqual(j["chapters"], [{"book": "甲书", "chapter": 1}])

    def test_export_markdown_and_prompt(self):
        self.add_issue("结尾在替读者算账")
        url = "http://%s:%d/api/export?fmt=md" % (self.host, self.port)
        with urllib.request.urlopen(url, timeout=5) as r:
            self.assertEqual(r.headers.get("Content-Type"), "text/plain; charset=utf-8")
            body = r.read().decode("utf-8")
        self.assertIn("# 批评账", body)
        self.assertIn("结尾在替读者算账", body)
        url2 = "http://%s:%d/api/export?fmt=prompt" % (self.host, self.port)
        with urllib.request.urlopen(url2, timeout=5) as r2:
            self.assertIn("critique-prompt.txt", r2.headers.get("Content-Disposition"))

    def test_map_empty_then_filled(self):
        code, j = self.req("/api/map")
        self.assertEqual(code, 200)
        self.assertEqual(j["issues"], [])
        iid = self.add_issue("结尾在替读者算账", depth="structure", chapter=6, scope="chapter")
        _, j2 = self.req("/api/map")
        self.assertEqual(len(j2["issues"]), 1)
        self.assertEqual(j2["issues"][0]["id"], iid)
        self.assertEqual(j2["issues"][0]["depth"], "structure")


class TestRules(Base):
    def test_second_current_is_blocked(self):
        iid = self.add_issue()
        a = self.add_pos(iid, "写法甲")
        b = self.add_pos(iid, "写法乙")
        self.assertEqual(self.req("/api/decide", {"position": a, "status": "accepted"})[0], 200)
        code, j = self.req("/api/decide", {"position": b, "status": "accepted"})
        self.assertEqual(code, 409, "同一问题不能有两条现行")
        self.assertEqual(j["conflict"], a)

    def test_supersede_unblocks(self):
        iid = self.add_issue()
        a = self.add_pos(iid, "旧写法")
        b = self.add_pos(iid, "新写法")
        self.req("/api/decide", {"position": a, "status": "accepted"})
        self.assertEqual(self.req("/api/supersede", {"old": a, "new": b})[0], 200)
        self.assertEqual(self.req("/api/decide", {"position": b, "status": "accepted"})[0], 200)
        nodes, _ = CM.load(self.tmp)
        self.assertEqual(nodes[a]["status"], "superseded")
        self.assertEqual([p["id"] for p in CM.settled(self.tmp)], [b])

    def test_argument_and_status_flow(self):
        iid = self.add_issue()
        p = self.add_pos(iid, "删掉点题段")
        self.assertEqual(self.req("/api/argument",
                                  {"position": p, "text": "那是我亲笔", "stance": "con"})[0], 200)
        self.assertEqual(self.req("/api/decide", {"position": p, "status": "rejected"})[0], 200)
        _, j = self.req("/api/map")
        pos = j["issues"][0]["positions"][0]
        self.assertEqual(pos["status"], "rejected")
        self.assertEqual(pos["args"][0]["stance"], "con")

    def test_settle_and_reopen(self):
        iid = self.add_issue()
        self.assertEqual(self.req("/api/settle", {"issue": iid})[0], 200)
        _, j = self.req("/api/map")
        self.assertEqual(j["issues"][0]["status"], "settled")
        self.assertEqual(self.req("/api/reopen", {"issue": iid})[0], 200)
        _, j2 = self.req("/api/map")
        self.assertEqual(j2["issues"][0]["status"], "open")


class TestTimelineApi(Base):
    def test_timeline_endpoint(self):
        iid = self.add_issue("第一个问题")
        p = self.add_pos(iid, "第一条写法")
        code, j = self.req("/api/timeline")
        self.assertEqual(code, 200)
        labels = [r["label"] for r in j["timeline"]]
        self.assertIn("记问题", labels)
        self.assertIn("提写法", labels)

    def test_timeline_order_and_limit(self):
        for i in range(3):
            self.add_issue("问题%d" % i)
        code, j = self.req("/api/timeline?n=2&order=desc")
        self.assertEqual(code, 200)
        rows = j["timeline"]
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["text"], "问题2", "倒序时最新的在前")
        self.assertEqual(rows[1]["text"], "问题1")

    def test_timeline_carries_version(self):
        iid = self.add_issue()
        v1 = self.add_pos(iid, "第一版")
        self.req("/api/revise", {"position": v1, "text": "第二版"})
        _, j = self.req("/api/timeline?n=20")
        vers = [r["version"] for r in j["timeline"] if r["type"] == "position"]
        self.assertIn(2, vers, "新版本要在否史里标出来")

    def test_prompt_budget_param(self):
        for i in range(20):
            iid = self.add_issue("问题%d" % i)
            pid = self.add_pos(iid, "写法%d" % i)
            self.req("/api/decide", {"position": pid, "status": "rejected"})
        url = "http://%s:%d/api/export?fmt=prompt&budget=300" % (self.host, self.port)
        with urllib.request.urlopen(url, timeout=5) as r:
            short = r.read().decode("utf-8")
        url2 = "http://%s:%d/api/export?fmt=prompt&budget=4000" % (self.host, self.port)
        with urllib.request.urlopen(url2, timeout=5) as r2:
            long = r2.read().decode("utf-8")
        self.assertLess(len(short), len(long))


class TestRepairApi(Base):
    def _orphan(self):
        p = self.tmp / "data" / "critique" / "nodes.jsonl"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"id": "n-orphan", "type": "position", "text": "挂空的写法",
                                 "issue": "n-gone", "status": "open",
                                 "anchor": {"book": "甲书", "chapter": 2}},
                                ensure_ascii=False) + "\n", encoding="utf-8")

    def test_repair_endpoint_and_reattach(self):
        self._orphan()
        iid = self.add_issue("目标问题", scope="chapter", chapter=2, book="甲书")
        code, j = self.req("/api/repair")
        self.assertEqual(code, 200)
        self.assertFalse(j["ok"])
        self.assertTrue(j["problems"][0]["options"])
        code, _ = self.req("/api/reattach", {"position": "n-orphan", "issue": iid})
        self.assertEqual(code, 200)
        _, d = self.req("/api/doctor")
        self.assertTrue(d["ok"], d["problems"])


class TestPromptArchiveApi(Base):
    def test_prompt_endpoint(self):
        iid = self.add_issue("某问题")
        self.add_pos(iid, "某写法")
        code, j = self.req("/api/prompt")
        self.assertEqual(code, 200)
        self.assertIn("某问题", j["text"])

    def test_archive_hides_issue(self):
        iid = self.add_issue("要收起的")
        self.req("/api/settle", {"issue": iid})
        code, _ = self.req("/api/archive", {"issue": iid})
        self.assertEqual(code, 200)
        _, m = self.req("/api/map")
        self.assertEqual(m["issues"], [], "收起后列表里不该有")
        _, a = self.req("/api/archive_plan")
        self.assertEqual(a["plan"], [], "已收起的不再出现在计划里")


class TestHealthApi(Base):
    def test_map_reports_health_and_size(self):
        self.add_issue("随便一条")
        _, j = self.req("/api/map")
        self.assertTrue(j["health"]["ok"])
        self.assertEqual(j["health"]["problems"], 0)
        self.assertGreater(j["size_kb"], 0)

    def test_resolve_double_endpoint(self):
        iid = self.add_issue()
        a = self.add_pos(iid, "甲")
        b = self.add_pos(iid, "乙")
        p = self.tmp / "data" / "critique" / "nodes.jsonl"
        with p.open("a", encoding="utf-8") as f:
            for pid in (a, b):
                f.write(json.dumps({"id": "e-" + pid, "type": "status", "target": pid,
                                    "status": "accepted", "by": "author"},
                                   ensure_ascii=False) + "\n")
        code, j = self.req("/api/resolve_double", {"issue": iid, "keep": b})
        self.assertEqual(code, 200)
        self.assertEqual(j["superseded"], [a])
        _, d = self.req("/api/doctor")
        self.assertTrue(d["ok"])


class TestMetaApi(Base):
    def test_signature_changes_with_writes(self):
        _, a = self.req("/api/signature")
        self.add_issue("改一下账")
        _, b = self.req("/api/signature")
        self.assertNotEqual(a["sig"], b["sig"], "写一条账，指纹必须变")

    def test_chapter_stats(self):
        self.add_issue("甲问题", scope="chapter", chapter=2, book="甲书")
        code, j = self.req("/api/chapters?stats=1")
        self.assertEqual(code, 200)
        row = j["chapters"][0]
        self.assertEqual((row["book"], row["chapter"], row["issues"]), ("甲书", 2, 1))

    def test_snapshot_is_html(self):
        self.add_issue("快照里要有我")
        url = "http://%s:%d/api/snapshot" % (self.host, self.port)
        with urllib.request.urlopen(url, timeout=10) as r:
            self.assertEqual(r.headers.get("Content-Type"), "text/html; charset=utf-8")
            body = r.read().decode("utf-8")
        self.assertIn("批评地图", body)
        self.assertIn("快照里要有我", body)


class TestReviseApi(Base):
    def test_revise_builds_chain(self):
        iid = self.add_issue()
        v1 = self.add_pos(iid, "第一版")
        self.req("/api/decide", {"position": v1, "status": "accepted"})
        code, j = self.req("/api/revise", {"position": v1, "text": "第二版"})
        self.assertEqual(code, 200)
        v2 = j["id"]
        nodes, _ = CM.load(self.tmp)
        self.assertEqual(nodes[v1]["status"], "superseded")
        self.assertEqual(nodes[v2]["status"], "open")
        code, vj = self.req("/api/versions?position=" + urllib.parse.quote(v2))
        self.assertEqual([x["text"] for x in vj["versions"]], ["第一版", "第二版"])

    def test_settle_many(self):
        a = self.add_issue("甲")
        b = self.add_issue("乙")
        self.req("/api/settle", {"issue": a})
        code, j = self.req("/api/settle_many", {"issues": [a, b]})
        self.assertEqual(code, 200)
        self.assertEqual(j["settled"], 1)
        _, m = self.req("/api/map")
        self.assertTrue(all(x["status"] == "settled" for x in m["issues"]))


class TestSourceApi(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="capp_src_"))
        self.texts = self.tmp / "texts"
        self.texts.mkdir()
        self.book = self.texts / "甲书.md"
        self.book.write_text("开头一段。\n\n盐埕的船靠岸时，风先从跳板上过来。\n\n结尾一段。",
                             encoding="utf-8")
        self.srv = APP.make_server(self.tmp, 0, texts=str(self.texts))
        self.host, self.port = self.srv.server_address[:2]
        self.th = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.th.start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def req(self, path, body=None):
        url = "http://%s:%d%s" % (self.host, self.port, path)
        data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        r = urllib.request.Request(url, data=data,
                                   headers={"Content-Type": "application/json"},
                                   method="POST" if body is not None else "GET")
        try:
            with urllib.request.urlopen(r, timeout=5) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode("utf-8"))

    def test_sources_and_paragraphs(self):
        code, j = self.req("/api/sources")
        self.assertEqual(code, 200)
        self.assertEqual(len(j["sources"]), 1)
        self.assertEqual(j["sources"][0]["paragraphs"], 3)
        code, p = self.req("/api/paragraphs?file=" + urllib.parse.quote(str(self.book)))
        self.assertEqual(code, 200)
        self.assertEqual(len(p["paragraphs"]), 3)

    def test_paragraphs_path_escape_refused(self):
        code, j = self.req("/api/paragraphs?file=" + urllib.parse.quote("C:/Windows/win.ini"))
        self.assertEqual(code, 400)
        self.assertIn("不在正文目录", j["error"])

    def test_context_finds_original(self):
        _, j = self.req("/api/issue", {"text": "开篇语感", "scope": "chapter", "chapter": 1,
                                       "quote": "盐埕的船靠岸时，风先从跳板上过来。"})
        iid = j["id"]
        _, pj = self.req("/api/position", {"issue": iid, "text": "保留原句"})
        code, c = self.req("/api/context?position=" + urllib.parse.quote(pj["id"]))
        self.assertEqual(code, 200)
        self.assertTrue(c["found"])
        self.assertEqual(c["index"], 1)
        self.assertIn("开头一段", c["before"])
        self.assertIn("结尾一段", c["after"])

    def test_context_missing(self):
        _, j = self.req("/api/issue", {"text": "某处", "scope": "chapter", "chapter": 1,
                                       "quote": "书里没有这句"})
        _, pj = self.req("/api/position", {"issue": j["id"], "text": "某写法"})
        code, c = self.req("/api/context?position=" + urllib.parse.quote(pj["id"]))
        self.assertEqual(code, 200)
        self.assertFalse(c["found"])


class TestErrors(Base):
    def test_bad_payload(self):
        url = "http://%s:%d/api/issue" % (self.host, self.port)
        r = urllib.request.Request(url, data=b"{oops", headers={"Content-Type": "application/json"})
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(r, timeout=5)
        self.assertEqual(ctx.exception.code, 400)

    def test_unknown_path(self):
        self.assertEqual(self.req("/api/nope", {})[0], 404)

    def test_undo_endpoint(self):
        iid = self.add_issue()
        self.assertEqual(self.req("/api/undo", {})[0], 200)
        _, j = self.req("/api/map")
        self.assertEqual(j["issues"], [])

    def test_quote_is_stored(self):
        iid = self.add_issue("这句不对", chapter=3, scope="chapter", quote="像一声踩镲")
        nodes, _ = CM.load(self.tmp)
        pos = [n for n in nodes.values() if n["type"] == "issue"][0]
        self.assertEqual(pos["anchor"]["quote"], "像一声踩镲")

    def test_empty_text_refused(self):
        code, j = self.req("/api/issue", {"text": "   "})
        self.assertEqual(code, 400)
        self.assertIn("不能为空", j["error"])


if __name__ == "__main__":
    unittest.main()
