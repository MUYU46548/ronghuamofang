# -*- coding: utf-8 -*-
"""`/config/punct_fix`：成品标点修复的开关与偏好（2026-12-06）。

| 方法 | 路径 | 干什么 |
|---|---|---|
| GET  | `/config/punct_fix` | 读出当前配置 + 出厂默认 + 合法值 |
| POST | `/config/punct_fix` | 写 `system.yaml` 的 `output.punct_fix`（定向改写 + 备份 + 回读） |

为什么单开一个配置节而不是塞进 `chapter`：它管的是**成品**（docx 那一步），
和“写多少字/怎么审”不是一类东西；混在一起以后没人分得清哪个开关影响哪一段。

纪律：写盘一律走 `utils.config_io.set_section_scalars`（保注释、备份、回读校验），
不整份 dump —— `system.yaml` 里那些注释是用户的说明书。
"""
from __future__ import annotations

from pathlib import Path

UNBALANCED_VALUES = ("warn", "fail")


def _current(root):
    from utils.punct_fix import DEFAULTS, load_config
    from utils.config_io import load_config_yaml
    try:
        # 直接读目标工作区的 system.yaml —— 不能用 load_pipeline_config()：
        # 它读的是**当前进程 cwd** 的那份，`--root` 场景会读错项目。
        cfg = load_config_yaml(str(Path(root) / "config" / "system.yaml"), default={}) or {}
    except Exception:                                          # noqa: BLE001
        cfg = {}
    return load_config(cfg), dict(DEFAULTS)


def handle_punct_fix_get(h):
    import nf_api as api
    opts, defaults = _current(api.ROOT)
    return 200, {
        "ok": True,
        "current": opts,
        "defaults": defaults,
        "path": "config/system.yaml",
        "field": "output.punct_fix",
        "on_unbalanced_values": list(UNBALANCED_VALUES),
        "note": ("出厂默认开启：stage7 生成 docx 后洗一遍中文标点与标点字体。"
                 "关掉就完全不动成品；追加规则只做字面替换，按顺序执行。"),
    }


def handle_punct_fix_set(h, body):
    import nf_api as api
    from utils.config_io import set_section_scalars

    body = body if isinstance(body, dict) else {}
    allowed = {"enabled", "fix_font", "font", "on_unbalanced", "extra_literal"}
    unknown = [k for k in body if k not in allowed]
    if unknown:
        return 400, {"ok": False, "error": "不认识的键：%s（只认 %s）"
                     % ("、".join(unknown), "、".join(sorted(allowed)))}

    values = {}
    if "enabled" in body:
        values["enabled"] = bool(body["enabled"])
    if "fix_font" in body:
        values["fix_font"] = bool(body["fix_font"])
    if "font" in body:
        values["font"] = str(body["font"] or "").strip()
    if "on_unbalanced" in body:
        v = str(body["on_unbalanced"] or "").strip().lower()
        if v not in UNBALANCED_VALUES:
            return 400, {"ok": False,
                         "error": "on_unbalanced 只认 %s" % " / ".join(UNBALANCED_VALUES)}
        values["on_unbalanced"] = v
    if "extra_literal" in body:
        rules = body["extra_literal"]
        if not isinstance(rules, list):
            return 400, {"ok": False, "error": "extra_literal 必须是列表（每条 {from, to}）"}
        clean = []
        for it in rules[:50]:
            if not isinstance(it, dict) or not str(it.get("from") or ""):
                return 400, {"ok": False, "error": "extra_literal 每条都要有 from（非空）"}
            clean.append({"from": str(it["from"]), "to": str(it.get("to") or "")})
        values["extra_literal"] = clean

    if not values:
        return 400, {"ok": False, "error": "没有要改的键"}

    ok, msg = set_section_scalars(("output", "punct_fix"), values,
                                  path=Path(api.ROOT) / "config" / "system.yaml")
    if not ok:
        return 500, {"ok": False, "error": msg}
    opts, _defaults = _current(api.ROOT)
    return 200, {"ok": True, "message": msg, "current": opts,
                 "note": "改完对下一次生成 docx 生效。"}


ROUTES = (
    ("GET", "/config/punct_fix", handle_punct_fix_get),
    ("POST", "/config/punct_fix", handle_punct_fix_set),
)
