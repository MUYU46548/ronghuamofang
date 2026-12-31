# -*- coding: utf-8 -*-
"""`GET /whoami` 的只读桌面端在场信号（2026-12-31，问卷 1231 N1=C）。

桌面端主进程启动 nf_api 时注入 NF_GUI_TOKEN → `desktop_present: true`；
只有后台服务/独立启动 → false。它**不是**写权限：`trusted_gui` 仍要求请求带
来源头 + 令牌，插件请求拿不到令牌，所以始终是 false。
"""

import io
import os
import sys
from pathlib import Path
from types import SimpleNamespace

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           "  → " + str(detail)[:260] if detail else ""))


def main():
    import nf_api_domains.project as P
    import utils.engine as ENG

    orig_load = P.api.load_all
    orig_root = P.api.ROOT
    orig_engine = ENG.resolve_engine
    old_tok = os.environ.get("NF_GUI_TOKEN")
    P.api.load_all = lambda: ({"gates": {"agent_mode": True}}, None)
    ENG.resolve_engine = lambda cfg: "dsh"
    P.api.ROOT = ROOT
    try:
        h = SimpleNamespace(headers={"X-Mofang-Source": "dsh-ronghuamofang"})
        os.environ["NF_GUI_TOKEN"] = "test-desktop-token"
        code, data = P.handle_whoami(h)
        check("桌面端启动时 desktop_present=true", code == 200 and data.get("desktop_present") is True)
        check("插件请求仍不是 trusted_gui（不给写权限）",
              data.get("trusted_gui") is False and data.get("token_present") is False)
        check("拒绝码说明令牌已签发但本次不是 GUI",
              data.get("refusal_code") == "NOT_GUI", data.get("refusal_code"))
        check("响应里不回显令牌值", "test-desktop-token" not in str(data))

        os.environ.pop("NF_GUI_TOKEN", None)
        code2, data2 = P.handle_whoami(h)
        check("独立后台服务 desktop_present=false", code2 == 200 and data2.get("desktop_present") is False)
        check("没有令牌时 refusal_code=GUI_TOKEN_MISSING",
              data2.get("refusal_code") == "GUI_TOKEN_MISSING", data2.get("refusal_code"))
    finally:
        P.api.load_all = orig_load
        P.api.ROOT = orig_root
        ENG.resolve_engine = orig_engine
        if old_tok is None:
            os.environ.pop("NF_GUI_TOKEN", None)
        else:
            os.environ["NF_GUI_TOKEN"] = old_tok

    print("\n" + "-" * 60)
    print("  PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    print("-" * 60)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
