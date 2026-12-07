# -*- coding: utf-8 -*-
"""写前问询台 HTTP 端到端自检（2026-12-02）。

## 为什么必须真起服务

只测 `utils.briefing` 的函数测不出四件事：
  ① `api.ROOT` 有没有被拷死（域模块反向依赖写成值拷贝 → 读写真实仓库）；
  ② `do_POST` 有没有把 body 真的传进来；
  ③ 路由有没有接上（elif 忘了加 = 404）；
  ④ **`POST /briefing/apply` 的 GUI 双因子闸真的拦得住外部 Agent 吗**。

**不碰真实仓库数据**：把 `scripts/ config/ prompts/ templates/` 复制到临时目录当 ROOT
起 nf_api，所有读写都落在临时目录。

用法：python tests/http/test_briefing_api.py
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
PORT = 8927
BASE = "http://127.0.0.1:%d" % PORT
GUI_TOKEN = "briefing-selftest-token"

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  → " + str(detail)[:220]) if detail else ""))


def req(method, path, body=None, timeout=20, gui=False):
    data = (json.dumps(body or {}, ensure_ascii=False).encode("utf-8")
            if method == "POST" else None)
    headers = {"Content-Type": "application/json", "X-Mofang-Source": "test"}
    if gui:
        headers["X-Mofang-Source"] = "gui"
        headers["X-Mofang-Token"] = GUI_TOKEN
    r = urllib.request.Request(BASE + path, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            payload = json.loads(e.read().decode("utf-8"))
        except Exception:                                      # noqa: BLE001
            payload = {}
        return e.code, payload
    except Exception as e:                                     # noqa: BLE001
        return 0, {"error": str(e)}


def wait_up(timeout=40):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            with urllib.request.urlopen(BASE + "/health", timeout=2):
                return True
        except Exception:                                      # noqa: BLE001
            time.sleep(0.4)
    return False


SPEC = {
    "schema": 1,
    "plan": {"title": "本格推理 · 密室拼图", "tags": ["推理"]},
    "answers": {"q_tone": {"mode": "pick", "oid": 0},
                "q_start": {"mode": "pick", "oid": 0}},
    "brain": "修表匠。所有坏表停在同一时刻。",
    "characters": [{"id": "c1", "name": "沈砚", "role": "落魄机关术师",
                    "motive": "找回师父的图纸", "tone": "寡言，短句",
                    "flaw": "不信人", "talk": "沉默"},
                   {"id": "c2", "name": "程砧", "role": "边城守卫队长",
                    "motive": "查清军械失窃", "tone": "硬",
                    "flaw": "急躁", "talk": "抢话"}],
    "relations": [{"a": "c1", "b": "c2", "type": "亦敌亦友"}],
    "entities": [{"name": "废屋", "cat": "地点", "desc": "城西老宅"},
                 {"name": "读数图", "cat": "物品", "desc": "换算铜盘"}],
    "outline": [{"t": "开局：图纸失窃", "st": "selected"},
                {"t": "支线：师徒旧账", "st": "idea"}],
}


def main():
    print("=" * 66)
    print("  写前问询台 HTTP 端到端")
    print("=" * 66)

    tmp = Path(tempfile.mkdtemp(prefix="nf_brief_api_"))
    for sub in ("scripts", "config", "prompts", "templates"):
        src = ROOT / sub
        if src.is_dir():
            shutil.copytree(src, tmp / sub,
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    (tmp / "data" / "setting").mkdir(parents=True)
    (tmp / "materials" / "raw").mkdir(parents=True)

    env = dict(os.environ)
    env["NF_LICENSE_ACK"] = "1"
    env["NF_GUI_TOKEN"] = GUI_TOKEN
    proc = subprocess.Popen(
        [PY, str(tmp / "scripts" / "nf_api.py"), "--port", str(PORT), "--root", str(tmp)],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, cwd=str(tmp))
    try:
        if not wait_up():
            print("\n[!] 服务没起来，跳过 HTTP 断言")
            check("服务起来（127.0.0.1:%d）" % PORT, False, "探活超时")
            return
        check("服务起来（127.0.0.1:%d）" % PORT, True)

        # ---------------- GET 题面 ----------------
        print("\n[G1] GET /briefing/questionnaire")
        st, d = req("GET", "/briefing/questionnaire")
        check("G1 200", st == 200, (st, d))
        # 2026-12-07（S2+S3）：题量不再是固定 15 —— 按题材组装，落在 [15, 200]。
        # 这条判据跟着口径改：查“在区间内且真的按题材组装过”，
        # 而不是继续钉死一个已经不成立的数字。
        _gt = d.get("total")
        check("G1 题量落在 [15, 200]（S2 的两端）",
              isinstance(_gt, int) and 15 <= _gt <= 200, _gt)
        check("G1 带分批信息", isinstance(d.get("batch_count"), int)
              and d["batch_count"] >= 1, (d.get("batch_index"), d.get("batch_count")))
        check("G1 带题材键（没题材时为空串，不瞎猜）",
              "genre_key" in d, list(d.keys()))
        check("G1 三层都在", len(d.get("layers") or []) == 3, d.get("layers"))
        check("G1 每题都带验收判据",
              all(str(q.get("accept") or "").strip() for q in d.get("questions") or []))
        check("G1 带话多三档", d.get("talk_levels") == ["抢话", "适中", "沉默"],
              d.get("talk_levels"))

        # ---------------- GET 规格书（还没答）----------------
        print("\n[G2] GET /briefing/spec（还没答）")
        st, d = req("GET", "/briefing/spec")
        check("G2 200", st == 200, (st, d))
        check("G2 exists=false（不是 404 —— 没答过是正常状态）",
              d.get("exists") is False, d)

        # ---------------- POST 保存（外部来源可写：创作决策）----------------
        print("\n[P1] POST /briefing/spec（外部来源也能存 —— 创作决策）")
        st, d = req("POST", "/briefing/spec", {"spec": SPEC})
        check("P1 200", st == 200, (st, d))
        check("P1 回执说明已答 2 题、总题数与题库一致",
              d.get("answered") == 2 and isinstance(d.get("total"), int)
              and 15 <= d["total"] <= 200, d)

        st, d = req("GET", "/briefing/spec")
        check("P1 回读 exists=true", d.get("exists") is True, d)
        check("P1 回读答题数 2", d.get("answered") == 2, d.get("answered"))
        check("P1 规格书真的落在临时根（没写真实仓库）",
              (tmp / "data" / "spec" / "spec.json").is_file())

        # 校验：坏题号必须 400
        st, d = req("POST", "/briefing/spec", {"spec": dict(SPEC, answers={"q_nope": {"mode": "pick", "oid": 0}})})
        check("P1 坏题号 → 400", st == 400 and "未知题号" in str(d.get("error")), (st, d))

        # ---------------- GET 预览 ----------------
        print("\n[G3] GET /briefing/preview（人读正文 + 映射摘要）")
        st, d = req("GET", "/briefing/preview")
        check("G3 200", st == 200, (st, d))
        md = d.get("markdown") or ""
        check("G3 正文有标题", "# 故事规格书" in md, md[:80])
        check("G3 已答的题写出了结论", "冷峻克制" in md, md[:400])
        check("G3 未答的题明写“未答”（不编造）", "未答（写作时留白，不瞎猜）" in md)
        check("G3 待选分支标明不写", "待选（不写，等你拍）" in md, md[-600:])
        check("G3 摘要里实体 2 条", d["stats"]["world"] == 2, d.get("stats"))
        check("G3 摘要里伏笔只算 selected（1 条）",
              d["stats"]["fragments"] == 1, d.get("stats"))

        # ---------------- POST apply：GUI 双因子 ----------------
        print("\n[P2] POST /briefing/apply —— 写设定集必须 GUI 双因子")
        st, d = req("POST", "/briefing/apply", {})
        check("P2 外部来源 → 403（Agent 不能替作者定稿）", st == 403, (st, d))
        # 403 的文案有两层来源，**两层的措辞都要能认**：
        #   ① 端点内的闸（is_trusted_gui）→ "写设定集属于定稿动作，只能在桌面端里做"
        #   ② agent_guard 的禁用名单闸（先命中）→ "只允许用户本人操作…不能代替用户审批"
        # 断言盯**语义**（说清"这是定稿动作 / 只能用户本人"），不盯字面 ——
        # 否则以后调整任何一层措辞都会假红（2026-12-02 就是这么红的）。
        err = str(d.get("error") or "")
        check("P2 403 说清了“只能用户本人 / 定稿动作”这层意思",
              ("用户本人" in err or "只能在桌面端" in err or "定稿" in err), err)
        check("P2 外部来源没写出 setting.json",
              not (tmp / "data" / "setting" / "setting.json").is_file())

        st, d = req("POST", "/briefing/apply", {}, gui=True)
        check("P2 GUI 来源 → 200", st == 200, (st, d))
        check("P2 回执带统计（2 人 / 2 实体 / 1 伏笔）",
              (d.get("stats") or {}).get("characters") == 2
              and (d.get("stats") or {}).get("world") == 2
              and (d.get("stats") or {}).get("fragments") == 1, d.get("stats"))
        sp = tmp / "data" / "setting" / "setting.json"
        check("P2 setting.json 真的落盘（临时根）", sp.is_file())
        if sp.is_file():
            setting = json.loads(sp.read_text(encoding="utf-8"))
            check("P2 四顶层键齐全",
                  set(setting) >= {"characters", "world", "plot_fragments", "timeline"})
            check("P2 只收 selected 分支",
                  len(setting["plot_fragments"]) == 1, setting["plot_fragments"])
            check("P2 未采用分支只在 _meta 里",
                  "师徒旧账" not in json.dumps(setting["plot_fragments"], ensure_ascii=False))

            # ---------------- 真实流水线：stage1 空转 ----------------
            print("\n[E1] 真实流水线：无素材 + 有设定集 → stage1 必须空转通过")
            # 写成临时 .py 再执行 —— `python -c` 传多行 class 定义会撞上缩进问题
            # （2026-12-02 实测：class 体里的 def 被压成一行 → IndentationError）。
            probe = tmp / "_probe_stage1.py"
            probe.write_text(
                "# -*- coding: utf-8 -*-\n"
                "import json, sys\n"
                "sys.path.insert(0, %r)\n"
                "import stage1_consolidate as s1\n"
                "\n"
                "class P:\n"
                "    def __init__(self):\n"
                "        self.done = None\n"
                "        self.failed = None\n"
                "\n"
                "    def mark_stage_done(self, n):\n"
                "        self.done = n\n"
                "\n"
                "    def set_stage(self, *a, **k):\n"
                "        self.failed = (a, k)\n"
                "\n"
                "p = P()\n"
                "ok, msg = s1.run_stage({}, {'materials': {'use_scraps': False}},\n"
                "                       p, None, None, client=object())\n"
                "print(json.dumps({'ok': ok, 'msg': msg, 'done': p.done,\n"
                "                  'failed': bool(p.failed)}, ensure_ascii=False))\n"
                % str(tmp / "scripts"), encoding="utf-8")
            # ⚠ encoding 必须显式给 utf-8（2026-12-03 修）：
            # 子进程里的项目代码把 stdout 包成了 UTF-8，而 Windows 上
            # `text=True` 默认按 GBK 解码 → 读线程抛 UnicodeDecodeError，
            # 输出被**静默吞成空串**（rc=0、stdout/stderr 都 0 字节），
            # 测试于是报“stage1 没通过”，看起来像流水线坏了。实测踩过。
            out = subprocess.run([PY, str(probe)], cwd=str(tmp),
                                 capture_output=True, text=True,
                                 encoding="utf-8", errors="replace", timeout=120)
            try:
                res = json.loads(out.stdout.strip().splitlines()[-1])
            except Exception:                                  # noqa: BLE001
                res = {"raw": (out.stdout or "")[-300:], "err": (out.stderr or "")[-300:],
                       "rc": out.returncode}
            check("E1 stage1 空转通过（无素材也能跑起来）", res.get("ok") is True, res)
            check("E1 stage1 被标 done 而不是 failed",
                  res.get("done") == 1 and res.get("failed") is False, res)

            # ---------------- stage2 摘要 ----------------
            print("\n[E2] stage2 输入：设定摘要读得到问询台的内容")
            code2 = ("import sys,json;sys.path.insert(0,%r);"
                     "from utils import setting_brief;"
                     "r=setting_brief.build('data/setting/setting.json');"
                     "print(json.dumps({'stats':r['stats'],'err':r['error'],"
                     "'has_shen':('沈砚' in r['block']),"
                     "'has_wu':('废屋' in r['block'])},ensure_ascii=False))"
                     % str(tmp / "scripts"))
            out2 = subprocess.run([PY, "-c", code2], cwd=str(tmp),
                                  capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", timeout=120)
            try:
                r2 = json.loads(out2.stdout.strip().splitlines()[-1])
            except Exception:                                  # noqa: BLE001
                r2 = {"raw": (out2.stdout or "")[-300:], "err": (out2.stderr or "")[-300:]}
            check("E2 摘要里 2 个角色", (r2.get("stats") or {}).get("characters") == 2, r2)
            check("E2 摘要里能读到主角名", r2.get("has_shen") is True, r2)
            check("E2 摘要里能读到地点", r2.get("has_wu") is True, r2)

        # ---------------- F. 从零出大纲（2026-12-05） ----------------
        # 作者原话：“我手上根本什么都没有，想用讨论功能从头搓一个大纲出来，能做到吗？”
        # 这条链原来是三个按钮接力（并进规格书 / 写进设定集 / 去流水线点阶段 2），
        # 缺什么还不告诉你。这里验新端点：先只读预检、缺项点名、未确认不动盘。
        print("\n[F] 从零出大纲：预检先说话，未确认不动盘")
        code, d = req("POST", "/briefing/to-outline", {})
        check("F1 非 GUI 403（外部 Agent 不能替作者拍板）", code == 403,
              (code, str(d.get("error"))[:60]))

        code, d = req("POST", "/briefing/to-outline", {}, gui=True)
        miss = (d.get("preflight") or {}).get("missing") or []
        check("F2 空书 → 400 且逐项点名", code == 400, (code, str(d.get("error"))[:80]))
        check("F2 点名“还没有定稿讨论”", any("定稿" in m for m in miss), miss)

        import re as _re
        pj = tmp / "config" / "project.yaml"
        _txt = pj.read_text(encoding="utf-8")
        _txt = _re.sub(r"(?m)^(\s*name:\s*).*$", r'\1"从零测试书"', _txt, count=1)
        _txt = _re.sub(r"(?m)^(\s*chapters:\s*).*$", r"\g<1>12", _txt, count=1)
        pj.write_text(_txt, encoding="utf-8")

        code, d = req("POST", "/briefing/to-outline", {}, gui=True)
        miss2 = (d.get("preflight") or {}).get("missing") or []
        check("F3 书名章数补齐后，只剩“没有定稿讨论”这一项",
              code == 400 and len(miss2) == 1 and "定稿" in miss2[0], (code, miss2))

        disc = tmp / "data" / "discuss" / "book"
        disc.mkdir(parents=True, exist_ok=True)
        (disc / "premise.json").write_text(json.dumps({
            "topic": "premise", "status": "decided",
            "summary": "修表匠的三块坏表停在同一时刻。",
            "constraints": {"must": ["所有时间都要能被读者算出"],
                            "must_not": ["不要解释机器原理"]},
        }, ensure_ascii=False), encoding="utf-8")

        code, d = req("POST", "/briefing/to-outline", {}, gui=True)
        pf = d.get("preflight") or {}
        check("F4 预检通过（200 + dry_run）", code == 200 and d.get("dry_run") is True,
              (code, d.get("hint", "")[:60]))
        check("F4 预检数到 1 条定稿讨论", pf.get("decided_threads") == 1, pf)
        check("F4 预检说清会跑阶段 1–2", "阶段 1" in str(d.get("hint") or ""), d.get("hint"))
        spec_p = tmp / "data" / "spec" / "spec.json"
        _before_spec = spec_p.read_bytes() if spec_p.exists() else b"<none>"
        code, d = req("POST", "/briefing/to-outline", {}, gui=True)
        _after_spec = spec_p.read_bytes() if spec_p.exists() else b"<none>"
        check("F5 预检**不写盘**（没确认就不许改规格书）", _before_spec == _after_spec,
              "" if _before_spec == _after_spec else "spec.json 被改了")

    finally:
        try:
            proc.terminate()
            proc.wait(timeout=10)
        except Exception:                                      # noqa: BLE001
            try:
                proc.kill()
            except Exception:                                  # noqa: BLE001
                pass
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n" + "=" * 66)
    print("  通过 %d / 失败 %d" % (len(PASS), len(FAIL)))
    for f in FAIL:
        print("   x " + f)
    print("=" * 66)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
