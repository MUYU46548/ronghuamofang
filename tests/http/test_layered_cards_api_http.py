# -*- coding: utf-8 -*-
"""分层状态卡 HTTP 自检（2026-12-23，第十二批接线；零 LLM）。

- GET /layered_cards 空卡表 200；Agent 来源也可读；
- 非 GUI 来源的 planning / entity_state / chapter_scope → 403，不写卡；
- GUI 来源：卷→篇→场景规划卡、分卷状态卡、章段映射都能写；
- 数据层坏值（篇缺卷 / 场景缺篇 / 地点建状态卡 / arc_progress 越界 / 裸名字参与实体）→ 400；
- GET 返回写入结果；文件创建在 `data/state/layered_cards.json`。

用法：python tests/http/test_layered_cards_api_http.py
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
    tmp = Path(tempfile.mkdtemp(prefix="nf_lcards_http_"))
    shutil.copytree(ROOT / "scripts", tmp / "scripts",
                    ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(ROOT / "config", tmp / "config",
                    ignore=shutil.ignore_patterns("history", "system.local.yaml"))
    shutil.copytree(ROOT / "prompts", tmp / "prompts",
                    ignore=shutil.ignore_patterns("history", "reference"))
    for d in ("data/setting", "data/state"):
        (tmp / d).mkdir(parents=True, exist_ok=True)
    (tmp / "data/setting/setting.json").write_text(json.dumps({
        "characters": [
            {"id": "c001", "name": "岑渡", "role": "引航员"},
            {"id": "c002", "name": "沈灯", "role": "记录员"},
        ],
        "world": {
            "locations": [{"id": "loc1", "name": "灰闸口"}],
            "factions": [{"id": "f001", "name": "灯枢堂"}],
            "items": [], "magic_system": [], "rules": [],
        },
    }, ensure_ascii=False, indent=2), encoding="utf-8")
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
    print("分层状态卡 HTTP 自检（分发器 + 非 GUI 403 + 三种写入口）")
    print("=" * 66)
    root = build_project()
    port = free_port()
    proc, ready = start(root, port)
    card_file = root / "data/state/layered_cards.json"
    try:
        check("nf_api 起来了", ready)
        if not ready:
            return 1

        print("\n【1】GET 只读（Agent 来源也可读）；空卡表不写盘")
        code, d = req(port, "GET", "/layered_cards", gui=False)
        check("GET /layered_cards 空卡表 200（Agent 可读）",
              code == 200 and d.get("ok") and d.get("exists") is False
              and not (d.get("planning") or {}).get("volume"), (code, d))
        check("空状态结构齐全（planning/entity_states/chapter_scopes）",
              isinstance(d.get("planning"), dict)
              and isinstance(d.get("entity_states"), dict)
              and isinstance(d.get("chapter_scopes"), dict), d)
        check("GET 不创建卡文件", not card_file.exists())

        print("\n【2】非 GUI 来源写入口 → 403，不写盘")
        payload = {"level": "volume", "card_id": "v1", "premise": "船队被困。"}
        code, d = req(port, "POST", "/layered_cards/planning", payload, gui=False)
        check("Agent 来源 planning → 403", code == 403, (code, d))
        code, d = req(port, "POST", "/layered_cards/entity_state",
                      {"volume": "v1", "entity_id": "character:c001"}, gui=False)
        check("Agent 来源 entity_state → 403", code == 403, (code, d))
        code, d = req(port, "POST", "/layered_cards/chapter_scope",
                      {"chapter": 2, "volume": "v1"}, gui=False)
        check("Agent 来源 chapter_scope → 403", code == 403, (code, d))
        check("三次被拒后仍未写卡文件", not card_file.exists())

        print("\n【3】GUI 来源：卷→篇→场景规划卡")
        code, d = req(port, "POST", "/layered_cards/planning", {
            "level": "volume", "card_id": "v1", "premise": "船队被困灰闸口。",
            "major_conflict": "缺粮。",
            "key_turning_points": ["发现旧钥匙", "雾散"],
            "start_state": "停摆。", "end_state": "找到出口。"})
        card = d.get("card") or {}
        check("volume 规划卡写入 200",
              code == 200 and d.get("ok") and card.get("premise") == "船队被困灰闸口。"
              and card.get("key_turning_points") == ["发现旧钥匙", "雾散"], (code, d))
        check("响应消息带层级与编号", "volume" in (d.get("message") or "")
              and "v1" in (d.get("message") or ""), d.get("message"))
        check("卡文件已创建", card_file.is_file())
        code, d = req(port, "POST", "/layered_cards/planning", {
            "level": "part", "card_id": "p1"})
        check("篇卡缺所属卷 → 400", code == 400 and "所属卷" in (d.get("error") or ""),
              (code, d))
        code, d = req(port, "POST", "/layered_cards/planning", {
            "level": "part", "card_id": "p1", "volume": "v1",
            "continuity_notes": "篇连续性"})
        check("篇卡带所属卷 → 200", code == 200 and d.get("ok"), (code, d))
        code, d = req(port, "POST", "/layered_cards/planning", {
            "level": "scene", "card_id": "s1", "volume": "v1"})
        check("场景卡缺所属篇 → 400", code == 400 and "所属篇" in (d.get("error") or ""),
              (code, d))
        code, d = req(port, "POST", "/layered_cards/planning", {
            "level": "scene", "card_id": "s1", "volume": "v1", "part": "p1",
            "continuity_notes": "场景连续性"})
        check("场景卡带卷+篇 → 200", code == 200 and d.get("ok"), (code, d))

        print("\n【4】GUI 来源：分卷状态卡")
        code, d = req(port, "POST", "/layered_cards/entity_state", {
            "volume": "v1", "entity_id": "character:c001",
            "participation_scope": "主角", "current_goal": "查清旧钥匙来历",
            "arc_progress": 20, "hidden_state": "暗记"})
        card = d.get("card") or {}
        check("角色状态卡写入 200",
              code == 200 and card.get("current_goal") == "查清旧钥匙来历"
              and card.get("arc_progress") == 20 and card.get("hidden_state") == "暗记",
              (code, d))
        code, d = req(port, "POST", "/layered_cards/entity_state", {
            "volume": "v1", "entity_id": "location:loc1"})
        check("地点不能建状态卡 → 400", code == 400 and "角色或势力" in (d.get("error") or ""),
              (code, d))
        before = card_file.read_bytes()
        code, d = req(port, "POST", "/layered_cards/entity_state", {
            "volume": "v1", "entity_id": "character:c001", "arc_progress": 120})
        check("arc_progress 越界 → 400 且说清 0–100",
              code == 400 and "0–100" in (d.get("error") or ""), (code, d))
        check("越界失败没有改坏卡文件", card_file.read_bytes() == before)
        code, d = req(port, "POST", "/layered_cards/entity_state", {
            "volume": "v1", "entity_id": "岑渡"})
        check("填裸名字 → 400", code == 400 and "不是已有实体编号" in (d.get("error") or ""),
              (code, d))
        # 同卷同实体可更新；未传字段沿用旧值
        code, d = req(port, "POST", "/layered_cards/entity_state", {
            "volume": "v1", "entity_id": "character:c001", "arc_progress": 30})
        card = d.get("card") or {}
        check("更新状态卡保留未传字段",
              code == 200 and card.get("arc_progress") == 30
              and card.get("current_goal") == "查清旧钥匙来历", (code, d))

        print("\n【5】GUI 来源：章段映射")
        code, d = req(port, "POST", "/layered_cards/chapter_scope", {
            "chapter": 2, "volume": "v1", "part": "p1", "scene": "s1",
            "participants": ["character:c001", "location:loc1"]})
        scope = d.get("scope") or {}
        check("章段映射写入 200",
              code == 200 and scope.get("volume") == "v1"
              and scope.get("participants") == ["character:c001", "location:loc1"],
              (code, d))
        code, d = req(port, "POST", "/layered_cards/chapter_scope", {
            "chapter": 3, "volume": "v1", "participants": ["岑渡"]})
        check("参与实体填裸名字 → 400", code == 400
              and "不是已有实体编号" in (d.get("error") or ""), (code, d))

        print("\n【6】GET 回读：三个区块都在；Agent 仍可读")
        code, d = req(port, "GET", "/layered_cards", gui=False)
        planning = d.get("planning") or {}
        vol = (planning.get("volume") or {}).get("v1") or {}
        sc = (d.get("chapter_scopes") or {}).get("2") or {}
        st = (((d.get("entity_states") or {}).get("volume") or {})
              .get("v1") or {}).get("character:c001") or {}
        check("GET 回读：exists=true + 卷/篇/场景 + 状态卡 + 章段映射",
              code == 200 and d.get("exists") is True
              and vol.get("premise") == "船队被困灰闸口。"
              and (planning.get("part") or {}).get("p1")
              and (planning.get("scene") or {}).get("s1")
              and st.get("current_goal") == "查清旧钥匙来历"
              and sc.get("volume") == "v1", d)

        print("\n【7】Agent 禁单覆盖三个写路径（读侧不拦）")
        sys.path.insert(0, str(root / "scripts"))
        from utils import agent_guard
        banned = set(agent_guard.FORBIDDEN_IN_AGENT_MODE)
        check("三条写路径都在 Agent 禁单",
              {"/layered_cards/planning", "/layered_cards/entity_state",
               "/layered_cards/chapter_scope"} <= banned, sorted(banned))
        check("GET /layered_cards 不在禁单", "/layered_cards" not in banned)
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
