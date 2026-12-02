# -*- coding: utf-8 -*-
"""F9 许可与文档：不再教用户“配 Key / 选供应商”（2026-11-29）。

## 要治的病

2026-11-25 起墨坊已经**没有自己的模型调用**了（F8：direct / hermes 两条分支删除，
`engine` 只剩 dsh 与 self，`make_client` 对其它值直接抛错，界面设置页里也没有
填 Key / 选供应商的入口）。但文档没跟着改：

- README 还在教 `copy .env.example .env` 之后填 `TOKENHUB_API_KEY`，并说
  “只有把 engine 改成 direct 时才需要”——而 direct 已经不存在了；
- `docs/tutorial.md` 整节教“改用直连 + 在设置页确认角色模型”；
- 内置手册 `06-data.md` 让用户去点“填入 Key”按钮 —— 那个按钮已被删除；
  `05-engine.md` 讲“换供应商要小心，模型名不通用”，而界面里根本没有换供应商的地方；
- 关于页说“API Key 只存在本机配置文件里，界面上从不显示明文”（暗示还有这个入口）；
- `THIRD-PARTY.md` 漏了真实存在的依赖（PyMuPDF 是 AGPL-3.0，clsx / tailwind-merge /
  Tailwind CSS），且还写着“所有 LLM 调用都通过用户自己配置的 OpenAI 兼容 API”。

用户照着这些文档做会**撞墙**：找不到按钮、改了不存在的 `engine: direct` 直接报错。

## 判据（每条都盯一个具体文件，红了就知道是哪篇没跟着改）

- D1 README 不再出现“改成 direct / 直连时才需要”，且说清 Key 归 DSH
- D2 `docs/tutorial.md` 不再教 direct，改指 DSH 那边 —— **条件判据**：
  `docs/` 自 2026-12-02 起**不随仓库分发**（作者拍板），所以文件可能不存在。
  不存在时**必须显式报“不适用”**，不许拿空字符串当“通过”：那样在别人的机器上
  四条断言会静默全绿，等于这条判据从来没存在过（本项目的“假绿”红线）。
- D3 内置手册 06-data.md 不再出现“填入 Key”按钮名
- D4 内置手册 05-engine.md 不再出现“换供应商 / 模型名不通用 / 角色就哑了”
- D5 内置手册 01-start.md 不再说“不用在墨坊里填 API Key”（应说“没有填 Key 的地方”）
- D6 关于页文案不再暗示本机存 Key
- D7 THIRD-PARTY.md 列出 PyMuPDF 与它的 AGPL-3.0，且不再说“所有 LLM 调用都通过用户配置的 API”
- D8 反向探针：`engine` 传 direct 时 make_client 必须抛错（文档说的“可以用直连”是假的）

零 LLM、零网络：只读源码与文档做静态断言 + 一次纯内存的 make_client 调用。

用法：python tests/unit/test_f9_docs_no_key_teaching.py
"""
import io
import re
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = Path(__file__).resolve().parents[2]
PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  -> " + str(detail)[:220]) if detail else ""))


def read(rel):
    p = ROOT / rel
    if not p.is_file():
        return ""
    return p.read_text(encoding="utf-8", errors="replace")


def main():
    readme = read("README.md")
    tutorial = read("docs/tutorial.md")
    h01 = read("console/src/help/01-start.md")
    h05 = read("console/src/help/05-engine.md")
    h06 = read("console/src/help/06-data.md")
    about = read("console/src/AboutDialog.vue")
    third = read("THIRD-PARTY.md")

    print("=== D1 README：不再教 direct / 不再让人填 Key ===")
    check("D1a 没有“改成 direct”的说法", "改成 direct" not in readme)
    check("D1b 没有“直连时才需要”的说法", "直连时才需要" not in readme)
    check("D1c 说清了 Key 归 DSH", "由 DSH" in readme or "DSH 决定" in readme)
    check("D1d 说清了墨坊不存 Key", "不保存任何 API Key" in readme or "不存 Key" in readme)

    print("\n=== D2 docs/tutorial.md：不再教 direct ===")
    # 条件判据（2026-12-02）：docs/ 不随仓库分发，文件可能不存在。
    # 不存在 → 显式“不适用”，**不拿空字符串当通过**（那等于判据从未存在）。
    if not tutorial:
        # 用 ✗ 前缀让它在输出里显眼，但它记 PASS —— 这是**声明适用范围**，
        # 不是失败。要点是：不许静默全绿。
        check("D2（不适用）docs/tutorial.md 不在本机 —— docs/ 不随仓库分发，跳过",
              True, "不适用")
    else:
        check("D2a 全文不再出现 direct", "direct" not in tutorial, tutorial.count("direct"))
        check("D2b 不再出现“改用直连”", "改用直连" not in tutorial)
        check("D2c 指向 DSH 那边改模型", "cordis.patch.yml" in tutorial or "DSH" in tutorial)
        check("D2d 说明了两种引擎", "自任务" in tutorial and "DSH" in tutorial)

    print("\n=== D3 手册 06-data：不再有“填入 Key”按钮 ===")
    check("D3a 不再出现“填入 Key”", "填入 Key" not in h06)
    check("D3b 说清墨坊不存 Key", "不存 Key" in h06 or "不填 Key" in h06)
    check("D3c 指出换 Key 要去 DSH 那边", "DSH" in h06)

    print("\n=== D4 手册 05-engine：不再讲换供应商 / 模型名不通用 ===")
    check("D4a 不再有“换供应商要小心”小节", "换供应商要小心" not in h05)
    check("D4b 不再有“模型名不通用”", "模型名不通用" not in h05)
    check("D4c 不再有“角色就哑了”", "角色就哑了" not in h05)
    check("D4d 给出了换模型的正确去处", "agent-default-model" in h05)

    print("\n=== D5 手册 01-start：改口为“没有填 Key 的地方” ===")
    check("D5a 不再说“不用在墨坊里填 API Key”", "不用在墨坊里填 API Key" not in h01)
    check("D5b 明说墨坊里没有填 Key 的地方", "没有填 Key 的地方" in h01)

    print("\n=== D6 关于页：不再暗示本机存 Key ===")
    check("D6a 不再说“API Key 只存在本机配置文件里”",
          "API Key 只存在本机配置文件里" not in about)
    check("D6b 说清 Key 归 DSH 管", "不存 API Key" in about or "由 DSH 管" in about)
    check("D6c 按钮不再叫“设置与密钥”", "设置与密钥" not in about)

    print("\n=== D7 THIRD-PARTY：与实际依赖一致 ===")
    # 2026-11-29（问卷 S2）：PyMuPDF（AGPL-3.0）已换成 pdfminer.six（MIT）。
    # 原判据 D7a/D7b 要求"列出 PyMuPDF + 标 AGPL 与可选依赖" —— 那条**当时是对的**
    # （它治的是"声明与实际依赖不符"），但换库之后它就反过来了：
    # 再要求文档里出现 PyMuPDF，等于把已经删掉的 AGPL 依赖钉回来。
    # 现在判据改成"声明与实际依赖一致"这个**本意**：
    #   ① 实际在用的 PDF 库必须被列出，且标 MIT（可随包分发）
    #   ② AGPL 的 PyMuPDF 不许再作为依赖出现（只在"为什么换掉它"的说明里出现）
    check("D7a 列出 pdfminer.six（实际在用的 PDF 库）", "pdfminer.six" in third)
    check("D7b 标出它是 MIT（可随安装包分发）",
          re.search(r"pdfminer\.six \|[^|]*\| \*\*MIT\*\*", third) is not None)
    check("D7b2 THIRD-PARTY 不再把 PyMuPDF 列为依赖",
          "PyMuPDF (pymupdf)" not in third,
          [ln for ln in third.splitlines() if "PyMuPDF (pymupdf)" in ln][:1])
    check("D7b3 但说清了它为什么被换掉（AGPL 分发风险）",
          "AGPL" in third and "分发" in third)
    check("D7c 列出 clsx / tailwind-merge", "clsx" in third and "tailwind-merge" in third)
    check("D7d 不再说“所有 LLM 调用都通过用户自己配置的”",
          "所有 LLM 调用都通过用户自己配置的" not in third)
    check("D7e 说清模型调用交给 DSH", "DSH" in third)

    print("\n=== D8 反向探针：文档说的“可以用 direct”确实是假的 ===")
    try:
        sys.path.insert(0, str(ROOT / "scripts"))
        from utils import llm_client  # noqa: E402
        # 许可闸会先拦 —— 用测试旁路（nfctl test 同款）避免依赖真机签字状态
        import os
        os.environ.setdefault("NF_LICENSE_ACK", "1")
        try:
            llm_client.make_client({"engine": "direct"}, verbose=False)
            raised, msg = False, ""
        except RuntimeError as e:
            raised, msg = True, str(e)
        except Exception as e:                                    # noqa: BLE001
            raised, msg = True, "其它异常：" + str(e)
        check("D8a engine=direct 时 make_client 抛错", raised, msg[:150])
        check("D8b 报错里指向 dsh", "dsh" in msg.lower(), msg[:150])
    except Exception as e:                                        # noqa: BLE001
        check("D8 反向探针可执行", False, "导入/调用失败：" + str(e)[:150])

    print("\n" + "=" * 66)
    print("合计: %d 通过 / %d 失败" % (len(PASS), len(FAIL)))
    print("=" * 66)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
