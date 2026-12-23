# -*- coding: utf-8 -*-
"""章后检查 HTTP 自检（2026-12-23，第十三批接线；零真实模型）。

- GET /chapter_check/options?chapter=1 → 世界规则 + 未作废状态变化记录（只读）；
- POST /chapter_check/run：空选择 / 无效编号 / 没有正文 → 400，不建 job；
- 有效选择且 NF_API_ALLOW_FAKE=1 → 202 + job；轮询 /jobs/{id} 得到：
  每类 1 条疑点（引文逐字命中 + start 对得上）、丢弃计数 0、只读（不写记录/正文/设定）；
- `/chapter_check/run` 在 `agent_guard.MONEY_ENDPOINTS` 与 `nf_api.NEEDS_MODEL_ENDPOINTS`；
  非 fake 模式下 agent_mode 外部来源会被花销闸拦（无授权）。

用法：python tests/http/test_chapter_check_api_http.py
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
sys.path.insert(0, str(ROOT / "scripts"))
TEST_TOKEN = "nf-test-gui-token-" + "0123456789abcdef" * 2
PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  -> " + str(detail)[:220]) if (detail and not cond) else ""))


def req(port, method, path, body=None, gui=True, timeout=30):
    data = (json.dumps(body or {}, ensure_ascii=False).encode("utf-8")
            if method == "POST" else None)
    headers = {"Content-Type": "application/json"}
    if gui:
        headers.update({"X-Mofang-Source": "gui", "X-Mofang-Token": TEST_TOKEN})
    else:
        headers["X-Mofang-Source"] = "agent"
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


def build_project():
    from utils import chapter_records as CR
    tmp = Path(tempfile.mkdtemp(prefix="nf_chcheck_http_"))
    shutil.copytree(ROOT / "scripts", tmp / "scripts",
                    ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(ROOT / "config", tmp / "config",
                    ignore=shutil.ignore_patterns("history", "system.local.yaml"))
    shutil.copytree(ROOT / "prompts", tmp / "prompts",
                    ignore=shutil.ignore_patterns("history", "reference"))
    for d in ("data/setting", "data/state", "data/chapters/raw"):
        (tmp / d).mkdir(parents=True, exist_ok=True)
    (tmp / "config/world_rules.yaml").write_text(
        "rules:\n"
        "  - name: 配给制\n"
        "    statement: 货币已废除，一切供给按配额发放。\n"
        "    forbidden: [外包]\n"
        "    severity: error\n",
        encoding="utf-8")
    (tmp / "data/setting/setting.json").write_text(json.dumps({
        "characters": [{"id": "c001", "name": "岑渡", "role": "引航员"}],
        "world": {"locations": [{"id": "loc1", "name": "灰闸口"}],
                  "factions": [], "items": [], "magic_system": [], "rules": []},
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    (tmp / "data/chapters/raw/01.md").write_text(
        "第一章\n岑渡在灰闸口捡到旧钥匙。\n", encoding="utf-8")
    ok, res = CR.save_state_change(
        tmp, chapter=1, kind="mental", subject_id="character:c001",
        quote="岑渡在灰闸口捡到旧钥匙。", from_value="警觉", to_value="慌乱",
        confirmed=True)
    assert ok, res
    return tmp


def start(root, port):
    env = dict(os.environ, NF_GUI_TOKEN=TEST_TOKEN, NF_LICENSE_ACK="1",
               NF_API_ALLOW_FAKE="1")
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


def _hashes(root):
    out = {}
    for rel in ("data/state/chapter_records.json", "data/state/story_state.json",
                "data/chapters/raw/01.md", "data/setting/setting.json"):
        p = Path(root) / rel
        out[rel] = hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None
    return out


def wait_job(port, jid, timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        code, d = req(port, "GET", "/jobs/" + jid)
        if code == 200 and d.get("state") in ("ok", "failed"):
            return d
        time.sleep(0.3)
    return {"state": "timeout"}


def main():
    print("=" * 66)
    print("章后检查 HTTP 自检（options 只读 / run 后台 job / 只返回不写记录）")
    print("=" * 66)
    root = build_project()
    port = free_port()
    proc, ready = start(root, port)
    before = _hashes(root)
    try:
        check("nf_api 起来了", ready)
        if not ready:
            return 1

        print("\n【1】GET options 只读列出规则 + 状态变化记录")
        code, d = req(port, "GET", "/chapter_check/options?chapter=1", gui=False)
        opts = d.get("options") or {}
        rules = opts.get("world_rules") or []
        mental = opts.get("mental_state") or []
        check("options 200（Agent 可读）",
              code == 200 and d.get("ok") and d.get("chapter") == 1
              and d.get("chapter_exists") is True, (code, d))
        check("世界规则有 1 条且带全字段",
              len(rules) == 1 and rules[0].get("name") == "配给制"
              and rules[0].get("forbidden") == ["外包"]
              and str(rules[0].get("id") or "").startswith("rule:"), rules)
        check("心理状态记录有 1 条（含人物名/起止状态）",
              len(mental) == 1 and mental[0].get("character_name") == "岑渡"
              and mental[0].get("from") == "警觉" and mental[0].get("to") == "慌乱", mental)
        check("未勾选的类别为空列表（不是 None）",
              all(isinstance(opts.get(k), list)
                  for k in ("item_ownership", "relationship_state", "mental_state")))
        code, d = req(port, "GET", "/chapter_check/options?chapter=0")
        check("非法章号 → 400", code == 400, (code, d))
        check("options 不写任何状态文件", _hashes(root) == before)

        print("\n【2】坏输入当场 400（不建 job）")
        rule_id = rules[0]["id"]
        sc_id = mental[0]["id"]
        code, d = req(port, "POST", "/chapter_check/run",
                      {"chapter": 1, "selection": {}}, gui=False)
        check("空选择 → 400 且说清“没有勾选”",
              code == 400 and "没有勾选" in (d.get("error") or ""), (code, d))
        code, d = req(port, "POST", "/chapter_check/run",
                      {"chapter": 1, "selection": {"world_rules": ["rule:nope"]}})
        check("不存在的规则编号 → 400", code == 400
              and "没有这条世界规则" in (d.get("error") or ""), (code, d))
        code, d = req(port, "POST", "/chapter_check/run",
                      {"chapter": 2, "selection": {"world_rules": [rule_id]}})
        check("没有正文的章 → 400", code == 400
              and "没有正文" in (d.get("error") or ""), (code, d))
        code, d = req(port, "POST", "/chapter_check/run",
                      {"chapter": 1, "selection": []})
        check("selection 不是对象 → 400", code == 400, (code, d))
        check("坏输入没有建 job（/jobs 仍 404）",
              req(port, "GET", "/jobs/does-not-exist")[0] == 404)

        print("\n【3】有效选择（安全假客户端）→ 202 job → 疑点 + 丢弃计数")
        code, d = req(port, "POST", "/chapter_check/run", {
            "chapter": 1,
            "selection": {"world_rules": [rule_id], "mental_state": [sc_id]}})
        jid = d.get("job_id") or ""
        check("有效选择 → 202 + job_id", code == 202 and d.get("ok") and jid, (code, d))
        job = wait_job(port, jid)
        check("job 完成 state=ok", job.get("state") == "ok", job)
        res = job.get("result") or {}
        check("结果带固定版本信息（revision_id / content_hash）",
              isinstance(res, dict) and (res.get("revision") or {}).get("revision_id")
              and (res.get("revision") or {}).get("content_hash"), res)
        f_rules = (res.get("findings") or {}).get("world_rules") or []
        f_mental = (res.get("findings") or {}).get("mental_state") or []
        check("世界规则 1 条疑点（来源在勾选集合、引文逐字、start 对得上）",
              len(f_rules) == 1
              and f_rules[0].get("source_ids") == [rule_id]
              and f_rules[0].get("quote") == "第一章"
              and f_rules[0].get("start") == 0, f_rules)
        check("心理状态 1 条疑点（来源在勾选集合）",
              len(f_mental) == 1 and f_mental[0].get("source_ids") == [sc_id]
              and (f_mental[0].get("anchor") or {}).get("quote") == "第一章", f_mental)
        stats = res.get("stats") or {}
        check("统计：findings=2 / discarded=0 / by_category 对得上",
              stats.get("findings") == 2 and stats.get("discarded") == 0
              and (stats.get("by_category") or {}).get("world_rules") == 1
              and (stats.get("by_category") or {}).get("mental_state") == 1, stats)
        check("结果没有自动建议（假客户端返回 null）",
              res.get("mental_state_suggestion") is None)
        check("检查没有写记录/正文/设定", _hashes(root) == before,
              {k: (before[k], _hashes(root)[k]) for k in before if before[k] != _hashes(root)[k]})

        print("\n【4】闸门：MONEY / NEEDS_MODEL；非 fake 外部来源被花销闸拦")
        from utils import agent_guard as AG
        import nf_api as api_mod
        check("/chapter_check/run 在 MONEY_ENDPOINTS",
              "/chapter_check/run" in AG.MONEY_ENDPOINTS)
        check("/chapter_check/run 在 NEEDS_MODEL_ENDPOINTS",
              "/chapter_check/run" in api_mod.NEEDS_MODEL_ENDPOINTS)
        import yaml
        cfg = yaml.safe_load((root / "config/system.yaml").read_text(encoding="utf-8"))
        gate = AG.money_gate(cfg, "/chapter_check/run", fake=False, root=root)
        check("非 fake 且没有花销授权 → money_gate 拦（engine 不是 self）",
              gate.get("blocked") is True and gate.get("reason") == "no-grant", gate)
        gate_fake = AG.money_gate(cfg, "/chapter_check/run", fake=True, root=root)
        check("fake 测试模式不拦（零花销）", gate_fake.get("blocked") is False, gate_fake)
        check("/chapter_check/options 不在花钱清单",
              not AG.is_money_endpoint("/chapter_check/options"))

        print("\n【5】规则源优先级：确认卡优先；没有确认卡时回落旧源")
        from utils import world_rule_cards as WRC
        okd, draft = WRC.draft_from_sources(root, confirmed=True)
        check("夹具：从旧源生成规则卡草稿", okd and draft.get("created") == 1, draft)
        card = (draft.get("cards") or [{}])[0]
        okc, _ = WRC.confirm_card(root, card.get("id"), confirmed=True)
        check("夹具：确认规则卡（成为已确认卡）", okc)
        code, d = req(port, "GET", "/chapter_check/options?chapter=1", gui=False)
        rules2 = (d.get("options") or {}).get("world_rules") or []
        check("有确认卡时 options 只列卡、标 rules_source=rule_cards",
              code == 200 and d.get("rules_source") == "rule_cards"
              and len(rules2) == 1 and rules2[0].get("name") == "配给制"
              and str(rules2[0].get("id") or "").startswith("rule:wr-")
              and "外包" in str(rules2[0].get("statement") or "")
              and d.get("warnings") == [], (code, d))
        card_id = rules2[0]["id"]
        code, d = req(port, "POST", "/chapter_check/run", {
            "chapter": 1, "selection": {"world_rules": [card_id]}})
        jid = d.get("job_id") or ""
        check("勾选确认卡 → 202 + job", code == 202 and jid, (code, d))
        job = wait_job(port, jid)
        f_rules2 = ((job.get("result") or {}).get("findings") or {}).get(
            "world_rules") or []
        check("确认卡进入章后检查：疑点来源 = 规则卡编号",
              job.get("state") == "ok" and len(f_rules2) == 1
              and f_rules2[0].get("source_ids") == [card_id], f_rules2)
        code, d = req(port, "POST", "/chapter_check/run", {
            "chapter": 1, "selection": {"world_rules": [rule_id]}})
        check("有确认卡时旧规则编号被拒（400）",
              code == 400 and "没有这条世界规则" in (d.get("error") or ""), (code, d))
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
