# -*- coding: utf-8 -*-
"""开卷前体检 HTTP 自检（12-13 报告卡 6；零 LLM、零模型）。

- GET /volume_health 无参数 → 200 + 可体检的卷清单；
- GET /volume_health?volume=1 → 200 + 该卷体检结果（六种原因样例 + 健康实体不出现）；
- 非法 start_chapter → 400；体检只读（跑两次结果一致、文件不变）。

用法：python tests/http/test_volume_health_api_http.py
"""
import hashlib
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
TEST_TOKEN = "nf-test-gui-token-" + "0123456789abcdef" * 2
PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                          ("  -> " + str(detail)[:220]) if (detail and not cond) else ""))


def req(port, method, path, body=None, timeout=30):
    data = (json.dumps(body or {}, ensure_ascii=False).encode("utf-8")
            if method == "POST" else None)
    headers = {"Content-Type": "application/json", "X-Mofang-Source": "gui",
               "X-Mofang-Token": TEST_TOKEN}
    r = urllib.request.Request("http://127.0.0.1:%d%s" % (port, path),
                               data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            payload = json.loads(e.read().decode("utf-8"))
        except Exception:                                       # noqa: BLE001
            payload = {}
        return e.code, payload


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _data_hash(root):
    """体检涉及的资料文件快照（不含 API 的审计日志/运行日志）。"""
    out = {}
    for rel in ("data/setting/setting.json", "data/state/chapter_records.json",
                "data/state/layered_cards.json", "data/state/story_state.json",
                "data/state/foreshadow_ledger.json"):
        p = Path(root) / rel
        if p.is_file():
            out[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def build_project():
    tmp = Path(tempfile.mkdtemp(prefix="nf_vhealth_http_"))
    shutil.copytree(ROOT / "scripts", tmp / "scripts",
                    ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(ROOT / "config", tmp / "config",
                    ignore=shutil.ignore_patterns("history", "system.local.yaml"))
    shutil.copytree(ROOT / "prompts", tmp / "prompts",
                    ignore=shutil.ignore_patterns("history", "reference"))
    sys.path.insert(0, str(tmp / "scripts"))
    # 隔离模块缓存：确保用 tmp 里的脚本
    for mod in list(sys.modules):
        if mod.startswith(("utils", "stage", "nf_api")):
            sys.modules.pop(mod, None)
    from utils import chapter_records as CR
    from utils import evidence_anchor as EA
    from utils import layered_cards as LC

    for d in ("data/setting", "data/state", "data/chapters/raw"):
        (tmp / d).mkdir(parents=True, exist_ok=True)
    (tmp / "data/setting/setting.json").write_text(json.dumps({
        "characters": [
            {"id": "c001", "name": "岑渡", "role": "引航员"},
            {"id": "c002", "name": "周砚清", "role": "巡夜人"},
            {"id": "c003", "name": "沈灯", "role": "记录员"},
            {"id": "c004", "name": "老葛", "role": "守闸人"},
            {"id": "c005", "name": "已删角色", "role": "临时"},
        ],
        "world": {"locations": [{"id": "loc1", "name": "灰闸口"}],
                  "factions": [{"id": "f001", "name": "灯枢堂"}],
                  "items": [], "magic_system": [], "rules": []},
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    t1 = "第一章\n灰闸口的灯在雨里亮着。\n"
    t2 = "第二章\n岑渡在灰闸口捡到旧钥匙。\n"
    t3 = "第三章\n老葛说关闸的人还没来。\n"
    (tmp / "data/chapters/raw/01.md").write_text(t1, encoding="utf-8")
    (tmp / "data/chapters/raw/02.md").write_text(t2, encoding="utf-8")
    (tmp / "data/chapters/raw/03.md").write_text(t3, encoding="utf-8")
    assert LC.save_planning_card(tmp, "volume", "1", premise="开卷前提", confirmed=True)[0]
    for eid in ("character:c001", "character:c003", "character:c004", "character:c005"):
        assert LC.save_entity_state_card(tmp, "1", eid, participation_scope="参与",
                                         arc_progress=10, confirmed=True)[0]
    assert LC.set_chapter_scope(tmp, 2, volume="1", participants=[
        "character:c001", "character:c002", "character:c003", "location:loc1"],
        confirmed=True)[0]
    assert LC.set_chapter_scope(tmp, 3, volume="1", participants=["character:c004"],
                                confirmed=True)[0]
    q2 = "岑渡在灰闸口捡到旧钥匙。"
    q3 = "老葛说关闸的人还没来。"
    ok, e1 = CR.save_event(tmp, chapter=2, title="捡到钥匙", content="事件",
                           quote=q2, related_entities=["character:c001"], confirmed=True)
    assert ok
    ok, e2 = CR.save_event(tmp, chapter=2, title="旧事", content="事件",
                           quote=q2, related_entities=["character:c002"], confirmed=True)
    assert ok
    ok, e3 = CR.save_event(tmp, chapter=3, title="门", content="事件",
                           quote=q3, related_entities=["character:c004"], confirmed=True)
    assert ok
    assert CR.void_record(tmp, e2["id"], "夹具", confirmed=True)[0]
    data = json.loads(CR.records_path(tmp).read_text(encoding="utf-8"))
    for ev in data["chapters"]["2"]["events"]:
        if ev["id"] == e1["id"]:
            ev["related_entities"] = list(ev["related_entities"]) + ["character:ghost_ref"]
    for ev in data["chapters"]["3"]["events"]:
        if ev["id"] == e3["id"]:
            ev["evidence"] = EA.make_anchor(tmp, 1, "灰闸口的灯在雨里亮着。")
    CR.records_path(tmp).write_text(json.dumps(data, ensure_ascii=False, indent=2),
                                    encoding="utf-8")
    (tmp / "data/chapters/raw/02.md").write_text(t2 + "又添了一句。\n", encoding="utf-8")
    sp = tmp / "data/setting/setting.json"
    setting = json.loads(sp.read_text(encoding="utf-8"))
    setting["characters"] = [c for c in setting["characters"] if c.get("id") != "c005"]
    sp.write_text(json.dumps(setting, ensure_ascii=False, indent=2), encoding="utf-8")
    return tmp


def start(root, port):
    env = dict(os.environ, NF_GUI_TOKEN=TEST_TOKEN, NF_LICENSE_ACK="1")
    proc = subprocess.Popen([str(PY), str(root / "scripts" / "nf_api.py"),
                             "--port", str(port), "--root", str(root)],
                            cwd=str(root), stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, env=env)
    for _ in range(60):
        try:
            code, _h = req(port, "GET", "/health", timeout=3)
            if code == 200:
                return proc, True
        except Exception:                                       # noqa: BLE001
            time.sleep(0.4)
    return proc, False


def stop(proc):
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()


def main():
    print("=" * 66)
    print("开卷前体检 HTTP 自检（分发器 + 六种原因 + 只读）")
    print("=" * 66)
    root = build_project()
    port = free_port()
    proc, ready = start(root, port)
    try:
        check("nf_api 起来了", ready)
        if not ready:
            return 1
        before = _data_hash(root)

        code, d = req(port, "GET", "/volume_health")
        check("GET /volume_health 无参数 → 200 + 卷清单",
              code == 200 and d.get("ok") and d.get("volumes") == ["1"]
              and d.get("cards_exists") is True, (code, d))
        code, d = req(port, "GET", "/volume_health?volume=1")
        check("GET /volume_health?volume=1 → 200",
              code == 200 and d.get("ok") and d.get("volume") == "1", (code, d))
        ents = {e.get("entity_id"): e for e in d.get("entities") or []}
        reasons = d.get("summary", {}).get("by_reason") or {}
        check("六种原因都被判出",
              all(reasons.get(k, 0) >= 1 for k in (
                  "missing_source", "unclaimed", "before_start", "voided",
                  "needs_review", "unresolved_reference")), reasons)
        check("健康实体 c003 不在结果里", "character:c003" not in ents, sorted(ents))
        check("问题带实体类型/编号/名称/问题列表/来源编号",
              ents.get("character:ghost_ref", {}).get("problems")
              and all(set(("reason", "label", "message", "source_ids")) <= set(pr)
                      for e in d["entities"] for pr in e["problems"]))
        code, d2 = req(port, "GET", "/volume_health?volume=9")
        check("不存在的卷 → 200 + 空结果 + notes",
              code == 200 and d2.get("entities") == [] and d2.get("notes"),
              (code, d2.get("notes")))
        code, d3 = req(port, "GET", "/volume_health?volume=1&start_chapter=x")
        check("非法 start_chapter → 400", code == 400, (code, d3))
        code, d4 = req(port, "GET", "/volume_health?volume=1&start_chapter=5")
        ents4 = {e.get("entity_id"): e for e in d4.get("entities") or []}
        check("显式 start_chapter=5 生效",
              code == 200 and "before_start" in
              {p.get("reason") for p in (ents4.get("character:c004") or {}).get("problems") or []},
              (code, d4.get("start_chapter")))
        check("体检只读：资料文件字节不变（审计日志除外）", _data_hash(root) == before,
              (before, _data_hash(root)))
        code, d5 = req(port, "GET", "/volume_health?volume=1")
        check("重复调用结果一致（幂等只读）",
              d5.get("summary") == d.get("summary"), (d.get("summary"), d5.get("summary")))
    finally:
        stop(proc)
        shutil.rmtree(root, ignore_errors=True)

    print("\n" + "=" * 60)
    print("  通过 %d / 失败 %d" % (len(PASS), len(FAIL)))
    for f in FAIL:
        print("    -", f)
    print("=" * 60)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
