# -*- coding: utf-8 -*-
"""首启收尾 6 项（0.13.1）的结构判据 —— 卡 0130-新装首启实走。

为什么用结构判据：这 6 项都是“首启那几步走错 / 说错”的可见问题，
cdp 真机走查在本机跑过（截图在 docs/screens），但 release-check 的
全量测试里需要一个不依赖 Electron 窗口、每次都能跑的回归锁。

锁的是“旧病不能复发”：
  1. 许可确认后重拉字数区间；读不到不拿 5000/9000 冒充
  2. 运行锁在流水线页有可见提示（不只 hover / 徽标）
  3. 向导确认 / 外部协作开关走应用内弹框 + 勾选护栏，不再 window.confirm
  4. 初始化后高级检查刷新
  5. 试写文案与前置阶段门一致；手册与界面同源
  6. 订阅引擎下运行前预估不显示恒为 0 的 ¥ / ¥300；失败阶段排在待运行前
"""
import io
import re
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

REPO = Path(__file__).resolve().parents[2]
APP = (REPO / "console" / "src" / "App.vue").read_text(encoding="utf-8")
HELP1 = (REPO / "console" / "src" / "help" / "01-start.md").read_text(encoding="utf-8")
HELP5 = (REPO / "console" / "src" / "help" / "05-engine.md").read_text(encoding="utf-8")

PASS, FAIL = [], []


def check(name, cond, extra=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  -> " + str(extra)) if extra else ""))


def func_body(src, name):
    m = re.search(r"^(?:async\s+)?function\s+%s\s*\(" % re.escape(name), src, re.M)
    if not m:
        return ""
    i = src.find("{", m.end())
    depth, j = 0, i
    while j < len(src):
        if src[j] == "{":
            depth += 1
        elif src[j] == "}":
            depth -= 1
            if depth == 0:
                return src[i:j + 1]
        j += 1
    return src[i:]


def main():
    print("=" * 58)
    print("  首启收尾 6 项（0.13.0 → 0.13.1）结构判据")
    print("=" * 58)

    # 1 许可确认后重拉字数区间 + 不冒充
    ack = func_body(APP, "onDisclaimerAck")
    check("1a 许可确认后重拉单章字数区间", "loadTargetWords()" in ack, ack[:160])
    ltw = func_body(APP, "loadTargetWords")
    check("1b loadTargetWords 不再用 5000/9000 兜底",
          "5000" not in ltw and "9000" not in ltw, ltw[:240])
    check("1c 读不到 / 读失败都置 available=false",
          ltw.count("available = false") >= 2 and "available = true" in ltw)
    check("1d 初始表单不摆假数（low/high 空串）",
          'form: { low: "", high: "" }' in APP)
    check("1e 页面在有值前禁用保存（!targetWords.available）",
          'targetWords.loading || !targetWords.available' in APP)

    # 2 运行锁可见提示
    check("2a 流水线页有可见锁定提示条（budget-banner）",
          'v-if="agentRunLocked" class="budget-banner"' in APP
          and "运行由外部驱动" in APP)
    check("2b 提示里有可点的关闭入口（openAgentConnect）",
          'class="mini primary" @click="openAgentConnect"' in APP)
    check("2c 锁提示指向设置 → 外部协作（不再说在流水线页关闭）",
          "流水线页关闭协作" not in APP and "设置 → 外部协作”关闭它" in APP)

    # 3 应用内确认框（不再 window.confirm）
    sub = func_body(APP, "submitInitWizard")
    con = func_body(APP, "confirmInitWizard")
    check("3a 初始化向导不再用 window.confirm", "window.confirm" not in sub, sub[:160])
    check("3b 向导改为应用内确认框 + 勾选护栏",
          "initConfirm" in sub and "d.agreed" in con
          and 'id="init-confirm-title"' in APP
          and 'v-model="initConfirm.agreed"' in APP)
    old_init_msg = '引擎：${initEngine.value || "dsh"}'
    check("3c 向导确认文案不再露出内部代号 dsh", old_init_msg not in APP)
    tg = func_body(APP, "toggleAgentMode")
    cam = func_body(APP, "confirmAgentMode")
    check("3d 外部协作开关不再用 window.confirm", "window.confirm" not in tg, tg[:160])
    check("3e 外部协作开关用应用内确认框 + 勾选护栏",
          "agentSwitchDlg" in tg and "d.agreed" in cam
          and 'id="agent-switch-title"' in APP
          and 'v-model="agentSwitchDlg.agreed"' in APP)

    # 4 初始化后高级检查刷新
    check("4a 初始化成功后重拉高级检查", "loadSelftest()" in con, con[-260:])

    # 5 试写文案与前置门一致 + 手册同源
    check("5a 旧误导文案已删", "试跑仅用于测试流水线可用性" not in APP)
    check("5b 新文案说明要先跑完阶段 1–3",
          "阶段 1–3 跑完后" in APP and "试写一章" in APP)
    check("5c 手册 01 同步说清前置阶段与外部协作锁",
          "阶段 1–3 跑完" in HELP1 and "外部协作" in HELP1 and "运行按钮会暂时禁用" in HELP1)
    check("5d 手册 05 同步说清试写前提", "要等阶段 1–3 跑完才可点" in HELP5)

    # 6 订阅引擎运行前预估不再显示 ¥；失败阶段优先
    est = APP[APP.find("<!-- 运行前 token / 费用预估确认 -->"):
              APP.find("<!-- 打回表单 -->")]
    check("6a 订阅引擎下不显示预计费用 ¥", 'v-if="!subscriptionEngine"' in est
          and "预计费用" in est)
    check("6b 订阅引擎下不显示 ¥300 预算条 / 费用列 / 价目表告警",
          'class="est-bar" v-if="!subscriptionEngine"' in est
          and '<th v-if="!subscriptionEngine">费用</th>' in est
          and "!subscriptionEngine && estDialog.data.unknown_rate_models.length" in est)
    check("6c 订阅引擎下有替代说明（token 上限）",
          "金额恒为 0" in est and "token 上限" in est)
    check("6e 订阅引擎下不再显示服务端 ¥ / engine 口径说明",
          'v-if="!subscriptionEngine" class="meta" style="margin-top: 8px;"' in est
          and "以上为 token 估算（仅供参考，非账单）" in est)
    m = re.search(r"const currentStageText = computed\(\(\) => \{.*?\n\}\);",
                  APP, re.S)
    cst = m.group(0) if m else ""
    check("6d 当前阶段：失败/被打回排在待运行之前",
          cst.find('=== "failed"') != -1
          and cst.find('=== "failed"') < cst.find('=== "pending"'))
    check("6f 当前阶段：自动重试中排在待运行之前（与“运行中”同级）",
          '"retrying"' in cst and cst.find('"retrying"') < cst.find('=== "pending"'))
    print("\n" + "-" * 58)
    print("  PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    if FAIL:
        for n in FAIL:
            print("   x " + n)
    print("-" * 58)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
