# -*- coding: utf-8 -*-
"""把 DSH 当前默认模型交给 DSH CLI（`--patch` 覆盖层，不改 DSH profile）。

为什么（2026-12-31 真机事故）：`engine: dsh` 走 `dsh --profile headless`；
DSH CLI 拒绝启动 desktop profile（"managed exclusively by the Electron application"）。
11-25 曾把桌面的 provider + agent-default-model 抄进 headless 的 patch；
桌面后来切到 commandcode，抄件仍是 opencode-go → 401 Invalid credential。
方寸能在 DSH 里直接用默认模型，是因为它是跑在 DSH 进程内的插件，读
`agentDefaultModel.currentSelection()`；命令行没有这个服务，所以这里读同一份
持久化来源——desktop profile 的 cordis.patch.yml——生成只含
`agent-default-model` 与所选 provider 定义的 `--patch` 覆盖层。

坑（实测）：PyYAML SafeLoader 按 YAML 1.1 把 `off` 解析成布尔 false，再 dump
成 `false` → DSH 的 reasoningEfforts 校验失败 → provider 没注册（NO_ADAPTER）。
这里用只认 true/false 的 YAML 1.2 风格 bool 解析，`off` 保持字符串。
"""
from __future__ import annotations

import hashlib
import os
import re
import tempfile
import threading
from copy import deepcopy
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml


class _Yaml12Loader(yaml.SafeLoader):
    """SafeLoader，但 `on/off/yes/no` 不当布尔（YAML 1.2 口径）。"""


_Yaml12Loader.yaml_implicit_resolvers = deepcopy(yaml.SafeLoader.yaml_implicit_resolvers)
for _ch, _resolvers in list(_Yaml12Loader.yaml_implicit_resolvers.items()):
    _Yaml12Loader.yaml_implicit_resolvers[_ch] = [
        (tag, rx) for tag, rx in _resolvers if tag != "tag:yaml.org,2002:bool"
    ]
_Yaml12Loader.add_implicit_resolver(
    "tag:yaml.org,2002:bool",
    re.compile(r"^(?:true|True|TRUE|false|False|FALSE)$"),
    list("tTfF"),
)


def dsh_home(env: Optional[Dict[str, str]] = None) -> Path:
    env = env if env is not None else os.environ
    raw = str(env.get("DSH_HOME") or "").strip()
    return Path(raw).expanduser() if raw else (Path.home() / ".dsh")


def desktop_profile_patch(home: Any = None) -> Path:
    base = Path(home).expanduser() if home else dsh_home()
    return base / "profiles" / "desktop" / "cordis.patch.yml"


def _load_entries(path: Path) -> List[Any]:
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    data = yaml.load(text, Loader=_Yaml12Loader)
    if not isinstance(data, list):
        raise RuntimeError("不是 YAML 列表：%s" % path)
    return data


def read_desktop_default_model(home: Any = None) -> Dict[str, Any]:
    """读桌面 profile 当前默认模型 + 它的 provider 定义；缺什么抛 RuntimeError。"""
    p = desktop_profile_patch(home)
    if not p.is_file():
        raise RuntimeError("找不到 DSH 桌面 profile 配置：%s" % p)
    entries = _load_entries(p)
    sel = next((e for e in entries if isinstance(e, dict)
                and e.get("id") == "agent-default-model"), None)
    if sel is None:
        raise RuntimeError("DSH 桌面 profile 里没有 agent-default-model（%s）" % p)
    cfg = sel.get("config") if isinstance(sel.get("config"), dict) else {}
    provider = str(cfg.get("provider") or "").strip()
    model = str(cfg.get("model") or "").strip()
    if not provider or not model:
        raise RuntimeError("DSH 桌面 profile 的 agent-default-model 缺 provider 或 model（%s）" % p)
    llm = next((e for e in entries if isinstance(e, dict)
                and e.get("id") == "llm-pi-ai"), None)
    providers = ((llm or {}).get("config") or {}).get("providers") if isinstance(llm, dict) else None
    prov_def = providers.get(provider) if isinstance(providers, dict) else None
    if not isinstance(prov_def, dict):
        raise RuntimeError("DSH 桌面默认模型的 provider “%s” 在 llm-pi-ai 里没有定义（%s）"
                           % (provider, p))
    agent_cfg: Dict[str, Any] = {"provider": provider, "model": model}
    if cfg.get("reasoningEffort") is not None:
        agent_cfg["reasoningEffort"] = cfg.get("reasoningEffort")
    return {
        "provider": provider,
        "model": model,
        "reasoningEffort": cfg.get("reasoningEffort"),
        "agent_config": agent_cfg,
        "provider_def": deepcopy(prov_def),
        "profile_patch": str(p),
    }


def overlay_entries(home: Any = None) -> List[Dict[str, Any]]:
    """两层覆盖：默认模型指向桌面当前选择；所选 provider 的定义也从桌面抄一份。"""
    m = read_desktop_default_model(home)
    return [
        {"id": "agent-default-model", "config": m["agent_config"]},
        {"id": "llm-pi-ai", "config": {"providers": {m["provider"]: m["provider_def"]}}},
    ]


def write_model_overlay(home: Any = None, temp_dir: Any = None) -> Path:
    """生成（内容寻址的）临时 --patch 文件；同样内容复用同一文件。"""
    text = yaml.safe_dump(overlay_entries(home), allow_unicode=True, sort_keys=False)
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]
    tdir = Path(temp_dir).expanduser() if temp_dir else Path(tempfile.gettempdir())
    tdir.mkdir(parents=True, exist_ok=True)
    p = tdir / ("nf_dsh_default_model_%s.yml" % digest)
    if not p.is_file() or p.read_text(encoding="utf-8", errors="replace") != text:
        # 并发放行时多个线程可能同时走到这里：临时文件按线程区分，再各自 os.replace。
        tmp = p.with_name(p.name + ".%d.%d.tmp" % (os.getpid(), threading.get_ident()))
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, p)
    return p
