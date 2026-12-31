# -*- coding: utf-8 -*-
"""DSH 默认模型镜像（2026-12-31）判据。

事故：engine: dsh 走 `--profile headless`，而 headless 的 patch 是 11-25 从桌面抄的
opencode-go；桌面后来换成 commandcode，副本过期 → 401 Invalid credential。
现在：每次调用读 DSH 桌面 profile 的 agent-default-model + 所选 provider 定义，
生成临时 --patch 覆盖层交给 headless；不改 DSH profile。

钉什么：
  1. 读桌面选择 / provider 定义；yaml 的 `off` 必须保持字符串（SafeLoader 会变 false，
     再 dump 成 false 会让 DSH 的 reasoningEfforts 校验失败 → NO_ADAPTER）。
  2. 缺 profile / 缺选择 / 缺 provider 定义 → 明确报错（不静默用旧通道）。
  3. overlay 只含 agent-default-model + 所选 provider，不写死 provider。
  4. DshClient(follow_dsh_default_model=True) 的普通调用 / 写作调用都带
     `--patch <模型镜像>`；写作调用再叠加禁工具 patch；关闭时回到旧行为（不带）。

用法：python tests/unit/test_dsh_model_overlay.py
"""
import io
import os
import shutil
import sys
import tempfile
from pathlib import Path

import yaml

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from utils import dsh_model_overlay as mo                      # noqa: E402
from utils.dsh_client import DshClient                         # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  → " + str(detail)[:260]) if detail else ""))


DESKTOP_PATCH = """# desktop profile user patch
- id: agent-default-model
  config:
    provider: commandcode
    model: deepseek/deepseek-v4.1-flash
    reasoningEffort: high
- id: llm-pi-ai
  config:
    providers:
      commandcode:
        displayName: CommandCode
        apiKeyEnv: COMMANDCODE_API_KEY
        api: openai-completions
        baseURL: https://api.commandcode.ai/provider/v1
        retryPolicy:
          mode: normal
          maxRetries: 5
        models:
          - id: deepseek/deepseek-v4.1-flash
            name: DeepSeek V4.1 Flash (latest)
            contextWindow: 1000000
            input:
              - text
              - image
            reasoningEfforts:
              off: null
              low: low
              medium: medium
              high: high
      opencode-go:
        apiKeyEnv: OPENCODE_GO_API_KEY
        models:
          - id: deepseek-v4.1-flash
            contextWindow: 1000000
"""


class _FakeProc:
    def __init__(self, stdout, stderr=""):
        self.stdin = io.StringIO()
        self.returncode = 0
        self._stdout = stdout
        self._stderr = stderr

    def communicate(self, timeout=None):
        return self._stdout, self._stderr


def _desktop_home(base):
    home = Path(base) / "dsh-home"
    p = home / "profiles" / "desktop" / "cordis.patch.yml"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(DESKTOP_PATCH, encoding="utf-8")
    return home


def test_read_and_overlay():
    print("=== 1. 读桌面选择 + provider 定义；off 保持字符串 ===")
    tmp = Path(tempfile.mkdtemp(prefix="nf_dsh_model_"))
    try:
        home = _desktop_home(tmp)
        m = mo.read_desktop_default_model(home)
        check("provider / model / reasoningEffort 从桌面 profile 读出来",
              m["provider"] == "commandcode"
              and m["model"] == "deepseek/deepseek-v4.1-flash"
              and m["reasoningEffort"] == "high", m)
        eff = (m["provider_def"].get("models") or [{}])[0].get("reasoningEfforts") or {}
        check("reasoningEfforts 的 off 保持字符串（不是布尔 false）",
              "off" in eff and False not in eff, list(eff)[:6])
        p = mo.write_model_overlay(home, tmp)
        check("overlay 文件生成在临时目录，名字带内容哈希",
              p.is_file() and p.name.startswith("nf_dsh_default_model_")
              and p.name.endswith(".yml"), p.name)
        raw = p.read_text(encoding="utf-8")
        entries = yaml.load(raw, Loader=mo._Yaml12Loader)
        ids = [e.get("id") for e in entries]
        check("overlay 只含 agent-default-model + llm-pi-ai（所选 provider）",
              ids == ["agent-default-model", "llm-pi-ai"]
              and list(entries[1]["config"]["providers"]) == ["commandcode"])
        check("overlay 真正指向 DSH 桌面当前模型",
              entries[0]["config"]["provider"] == "commandcode"
              and entries[0]["config"]["model"] == "deepseek/deepseek-v4.1-flash"
              and entries[0]["config"]["reasoningEffort"] == "high")
        p2 = mo.write_model_overlay(home, tmp)
        check("同内容复用同一个 overlay 文件（幂等）", p2 == p)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_errors():
    print("=== 2. 反例：缺桌面 profile / 缺默认模型 / provider 没定义 ===")
    tmp = Path(tempfile.mkdtemp(prefix="nf_dsh_model_err_"))
    try:
        empty_home = Path(tmp) / "empty-home"
        empty_home.mkdir()
        try:
            mo.read_desktop_default_model(empty_home)
            check("缺 desktop profile → 报错", False)
        except RuntimeError as e:
            check("缺 desktop profile → 报错", "找不到" in str(e), str(e))

        home = Path(tmp) / "no-sel-home"
        p = home / "profiles" / "desktop" / "cordis.patch.yml"
        p.parent.mkdir(parents=True)
        p.write_text("- id: llm-pi-ai\n  config:\n    providers: {}\n", encoding="utf-8")
        try:
            mo.read_desktop_default_model(home)
            check("缺 agent-default-model → 报错", False)
        except RuntimeError as e:
            check("缺 agent-default-model → 报错", "agent-default-model" in str(e), str(e))

        home2 = Path(tmp) / "no-prov-home"
        p = home2 / "profiles" / "desktop" / "cordis.patch.yml"
        p.parent.mkdir(parents=True)
        p.write_text(
            "- id: agent-default-model\n  config:\n    provider: missing-prov\n"
            "    model: m1\n- id: llm-pi-ai\n  config:\n    providers: {}\n",
            encoding="utf-8")
        try:
            mo.read_desktop_default_model(home2)
            check("provider 在 llm-pi-ai 里没定义 → 报错", False)
        except RuntimeError as e:
            check("provider 在 llm-pi-ai 里没定义 → 报错", "missing-prov" in str(e), str(e))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _fake_ok_stdout():
    return ('{"type":"session","sessionId":"s-stub"}\n'
            '{"type":"final","sessionId":"s-stub","reason":{"kind":"completed"},"text":"ok"}\n')


def test_client_wiring():
    print("=== 3. DshClient 接线：普通 / 写作调用都带模型镜像 ===")
    tmp = Path(tempfile.mkdtemp(prefix="nf_dsh_wire_"))
    old_home = os.environ.get("DSH_HOME")
    try:
        home = _desktop_home(tmp)
        os.environ["DSH_HOME"] = str(home)
        captured = {}

        def fake_spawn(cmd, wd):
            captured["cmd"] = list(cmd)
            return _FakeProc(_fake_ok_stdout())

        task = Path(tmp) / "plain_task.md"
        task.write_text("# 任务\n写个结果。\n", encoding="utf-8")
        c = DshClient(dsh_bin="dsh", follow_dsh_default_model=True)
        c._spawn = fake_spawn
        res = c.run_task(task, workdir=str(tmp))
        cmd = captured.get("cmd") or []
        patches = [cmd[i + 1] for i, x in enumerate(cmd) if x == "--patch"]
        check("开启跟随：普通调用把 DSH 桌面模型作为 --patch 交给 CLI",
              res.get("exit_code") == 0 and len(patches) == 1
              and "nf_dsh_default_model_" in patches[0],
              (res.get("exit_code"), patches))

        task_w = Path(tmp) / "stage4_ch01_g1.md"
        task_w.write_text("# 写作任务\n写正文。\n", encoding="utf-8")
        captured.clear()
        c2 = DshClient(dsh_bin="dsh", follow_dsh_default_model=True)
        c2._spawn = fake_spawn
        res2 = c2.run_task(task_w, workdir=str(tmp))
        cmd2 = captured.get("cmd") or []
        patches2 = [cmd2[i + 1] for i, x in enumerate(cmd2) if x == "--patch"]
        check("写作调用：模型镜像 + 禁工具边界两份 patch 都在（--patch 可重复）",
              res2.get("exit_code") == 0 and len(patches2) == 2
              and any("nf_dsh_default_model_" in p for p in patches2)
              and any("nf_dsh_writing_patch" in p for p in patches2),
              patches2)

        c3 = DshClient(dsh_bin="dsh")       # 默认关闭：保持旧契约（测试/离线可重复）
        check("关闭时 _model_overlay() = None（不影响离线桩）",
              c3._model_overlay() is None)
    finally:
        if old_home is None:
            os.environ.pop("DSH_HOME", None)
        else:
            os.environ["DSH_HOME"] = old_home
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    test_read_and_overlay()
    test_errors()
    test_client_wiring()
    print("\n结果：PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    if FAIL:
        print("失败项：" + "；".join(FAIL))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
