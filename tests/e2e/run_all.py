# -*- coding: utf-8 -*-
"""e2e 一键验收：起服务 → 跑套件 → 收尾，只杀自己起的 PID。

为什么要有它（2026-11-17，作者点名"改界面要手工起四个服务、失败还分不清真红还是环境红"）：

  1. `e2e_ux_verify.py` 要**四个**外部服务（静态 8091 / mock 8798 / 冷启动 mock 8797 /
     真后端 8799）。手工起服务时最容易漏一个，缺服务不会报错，只会以 30 秒超时的形式
     长出几十条假红 —— 看着像产品坏了，其实是没执行。
  2. mock 是有状态的假后端：上一轮"候选已采用"会留到下轮，按钮直接 disabled → 超时假红。
     本入口每轮**新起进程**，状态天然干净。
  3. 端口固定就会撞本机的常驻服务（8091 常被占）。撞了不许抢、不许杀别人的进程，
     所以这里**自动找空闲端口**，再通过环境变量告诉子脚本（子脚本已支持 env 覆盖）。

用法：
    python tests/e2e/run_all.py                 # 跑全部四套
    python tests/e2e/run_all.py --only ux        # 只跑全站 UX
    python tests/e2e/run_all.py --only metrics,discuss-api
    python tests/e2e/run_all.py --list           # 看有哪些套件
    python tests/e2e/run_all.py --keep-services  # 跑完留服务（调试用，自己负责收尾）

状态语义（项目纪律：缺依赖/缺服务 = 未执行 ≠ 失败）：
    PASS / FAIL / SKIP —— 只有 FAIL 让退出码非 0。
"""
from __future__ import annotations

import argparse
import io
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[2]
E2E = ROOT / "tests" / "e2e"
DIST = ROOT / "console" / "renderer" / "dist"

# ---------------------------------------------------------------------------
# 套件登记表：一条记录 = 一个脚本 + 它要什么
#   stack=True  需要 run_all 起四个服务（静态 + mock + cold + 真后端）
#   browser=True 需要 playwright + 构建产物
#   ports       {环境变量名: 默认端口}，由本入口挑空闲端口后注入
# ---------------------------------------------------------------------------
SUITES = {
    "nav-groups": {
        "script": "e2e_nav_groups.py",
        "desc": "导航分组与写作讨论（分组标题人话 / 更多下拉 / 结论卡不挤对话区 / 布局设置 / 窄屏回退）",
        "stack": True,
        "browser": True,
        # 2026-12-06：设置页整节要 `/state`（`models` 由它回填），没后端就整页不渲染。
        # 给它真 nf_api，别让“没起后端”伪装成“界面坏了”。
        "env": {"NF_E2E_SITE": "http://127.0.0.1:{site}",
                "NF_E2E_REAL": "http://127.0.0.1:{real}"},
    },
    "layout-guard": {
        "script": "e2e_layout_guard.py",
        "desc": "逐页布局健康（无子元素被压成一栏宽 / 无横向溢出 / 无纵向异常拉伸）",
        "stack": True,
        "browser": True,
        "env": {"NF_E2E_SITE": "http://127.0.0.1:{site}"},
    },
    "ux": {
        "script": "e2e_ux_verify.py",
        "desc": "全站 UX（工作流条 / 命令面板 / 快捷键 / 暗色 / 候选人 / 截图自检）",
        "stack": True,
        "browser": True,
        "env": {"NF_E2E_SITE": "http://127.0.0.1:{site}",
                "NF_E2E_MOCK": "http://127.0.0.1:{mock}",
                "NF_E2E_COLD": "http://127.0.0.1:{cold}",
                "NF_E2E_REAL": "http://127.0.0.1:{real}"},
    },
    "writing-rules": {
        "script": "e2e_writing_rules.py",
        "desc": "作品写作约束面板（迁移后：真规则/字数/保存请求/无 console 报错）",
        "stack": True,
        "browser": True,
        "env": {"NF_E2E_SITE": "http://127.0.0.1:{site}",
                "NF_E2E_MOCK": "http://127.0.0.1:{mock}"},
    },
    "panels": {
        "script": "e2e_panels_migrated.py",
        "desc": "三块小面板迁 Tailwind（交接稿/质量趋势/指南针：色令牌/等高/SVG fill/交互）",
        "stack": True,
        "browser": True,
        "env": {"NF_E2E_SITE": "http://127.0.0.1:{site}",
                "NF_E2E_MOCK": "http://127.0.0.1:{mock}"},
    },
    "panels-a": {
        "script": "e2e_panels_a_migrated.py",
        "desc": "A 档三面板迁 Tailwind + 新基座（残稿/伏笔/写作预设：UiTable 列宽/徽标色/等高/暗色）",
        "stack": True,
        "browser": True,
        "env": {"NF_E2E_SITE": "http://127.0.0.1:{site}",
                "NF_E2E_MOCK": "http://127.0.0.1:{mock}"},
    },
    "cost": {
        "script": "e2e_cost_overview.py",
        "desc": "成本页用量总览（日折线点数/补零/预测虚线/限额条/按模型占比/暗色）",
        "stack": True,
        "browser": True,
        "env": {"NF_E2E_SITE": "http://127.0.0.1:{site}",
                "NF_E2E_MOCK": "http://127.0.0.1:{mock}"},
    },
    "settings-a": {
        "script": "e2e_settings_a_migrated.py",
        "desc": "A 档第二批四面板（设定目录/词表/引用核对/素材裁决：v-model回读/几何/徽标/暗色）",
        "stack": True,
        "browser": True,
        "env": {"NF_E2E_SITE": "http://127.0.0.1:{site}",
                "NF_E2E_MOCK": "http://127.0.0.1:{mock}"},
    },
    "f4b1": {
        "script": "e2e_f4_base1.py",
        "desc": "F4 子项二第一批（5 面板换基座：UiButton border-style / 30px / UiCard 类名钩子）",
        "stack": True,
        "browser": True,
        "env": {"NF_E2E_SITE": "http://127.0.0.1:{site}",
                "NF_E2E_MOCK": "http://127.0.0.1:{mock}"},
    },
    "f4b3": {
        "script": "e2e_f4_base3.py",
        "desc": "F4 子项二第三批（精修/审阅台/分章/审稿/账本：30px / border-style / 定位钩子 / danger 档不越界）",
        "stack": True,
        "browser": True,
        "env": {"NF_E2E_SITE": "http://127.0.0.1:{site}",
                "NF_E2E_MOCK": "http://127.0.0.1:{mock}"},
    },
    # 2026-12-01 补登记。自带 fixture 工作区 + 真 nf_api + 静态服务，不依赖四件套。
    # 它 2026-11-19 就写好了（当时 38/38），但没进表 —— 而此后 chapterView 默认值
    # 从 list 改成 desk，`.judge` 面板不再渲染，套件从此跑不通却没人发现。
    "judge": {
        "script": "e2e_judge_panel.py",
        "desc": "判定面板（整本一页 / 单章 / 勾事件 / 裁定 / 改标准 / 证据分级 / 空书 404 放行）",
        "stack": False,
        "browser": True,
        "env": {"NF_E2E_JUDGE_API_PORT": "{judge_api}",
                "NF_E2E_JUDGE_SITE_PORT": "{judge_site}"},
    },
    # 2026-12-01：OutlineView 与 StylePanel 此前几乎零覆盖（ux 只碰了 .ov-multi
    # 那一小片）。这两块是剩余裸 <button> 最多的面板之一，按“没覆盖的先补套件
    # 再迁”先补在这里。
    "outline-style": {
        "script": "e2e_outline_style.py",
        "desc": "大纲页 + 文风页（子页签切换 / .on 选中态钩子 / 30px / border-style / pageerror）",
        "stack": True,
        "browser": True,
        "env": {"NF_E2E_SITE": "http://127.0.0.1:{site}",
                "NF_E2E_MOCK": "http://127.0.0.1:{mock}"},
    },
    # 2026-12-01：审稿页 21 个按钮，此前只有 3 个选择器被任何 e2e 碰过。
    "review-console": {
        "script": "e2e_review_console.py",
        "desc": "审稿页（主按钮唯一 / 批准二次确认 / 折叠区开关 / 30px / 定位钩子）",
        "stack": True,
        "browser": True,
        "env": {"NF_E2E_SITE": "http://127.0.0.1:{site}",
                "NF_E2E_MOCK": "http://127.0.0.1:{mock}"},
    },
    # 2026-12-01：剩下 400+ 裸 <button> 散布在 20 多个面板里，其中十几个没有
    # 任何 e2e 覆盖。`mini` 与 `UiButton` 的 md 档逐项同值，所以对纯 `.mini`
    # 按钮换基座是**等价替换** —— 这条判据在全站走一遍页签，把所有渲染出来的
    # mini 族按钮的几何摆在一起比，一条覆盖几百个按钮。
    "btn-geometry": {
        "script": "e2e_btn_geometry.py",
        "desc": "全站按钮几何等价审计（30px / 12px / 8px / solid / 1px / 同文案等价）",
        "stack": True,
        "browser": True,
        "env": {"NF_E2E_SITE": "http://127.0.0.1:{site}",
                "NF_E2E_MOCK": "http://127.0.0.1:{mock}"},
    },
    "plan-board": {
        "script": "e2e_plan_board.py",
        "desc": "规划四态（清单/画布双视图 + 拖拽落点即状态 + 状态真写回 mock）",
        "stack": True,
        "browser": True,
        "env": {"NF_E2E_SITE": "http://127.0.0.1:{site}",
                "NF_E2E_MOCK": "http://127.0.0.1:{mock}"},
    },
    "metrics": {
        "script": "e2e_chapter_metrics_ui.py",
        "desc": "这一章体检面板（节级字数表 / 文风数 / 命中项变批注）",
        "stack": False,
        "browser": True,
        "env": {"NF_E2E_METRICS_SITE_PORT": "{site}",
                "NF_E2E_METRICS_API_PORT": "{metrics_api}"},
    },
    "discuss-ui": {
        "script": "e2e_discuss_ai_turn_ui.py",
        "desc": "讨论面板让 AI 说一轮（流式上屏 / 闭嘴按钮 / 真能停）",
        "stack": False,
        "browser": True,
        "env": {"NF_E2E_SITE_PORT": "{site}",
                "NF_E2E_DISCUSS_API_PORT": "{discuss_api}"},
    },
    "discuss-api": {
        "script": "e2e_discuss_ai_turn_api.py",
        "desc": "讨论端点真 HTTP（开题 / AI 轮 / 停止 / 残片落盘）",
        "stack": False,
        "browser": False,
        "env": {"NF_E2E_DISCUSS_API_PORT": "{discuss_api}"},
    },
    "stop": {
        "script": "e2e_stop_keeps_draft.py",
        "desc": "停止不亏稿（残稿落盘 / 已完成章不变 / CWD 隔离）",
        "stack": False,
        "browser": False,
        "env": {"NF_E2E_STOP_PORT": "{stop_api}"},
    },
    "para": {
        "script": "e2e_paragraph_refine.py",
        "desc": "段落级精修（采用真改稿 / 冲突不覆盖 / 放弃不动）",
        "stack": False,
        "browser": False,
        "env": {"NF_E2E_PARA_PORT": "{para_api}"},
    },
    "rewrite": {
        "script": "e2e_rewrite_lands.py",
        "desc": "整章重写（产物真落盘 / 只动目标章 / 失败自动放回旧稿）",
        "stack": False,
        "browser": False,
        "env": {"NF_E2E_REWRITE_PORT": "{rewrite_api}"},
    },
    "short": {
        "script": "e2e_short_chapter.py",
        "desc": "偏短章处置（严重偏短转加强模式 / 中度偏短转扩写，都不空转）",
        "stack": False,
        "browser": False,
        "env": {"NF_E2E_SHORT_PORT_A": "{short_api_a}",
                "NF_E2E_SHORT_PORT_B": "{short_api_b}"},
    },
    # 2026-11-20 收进来：这条链是 docs/evidence/full-chain-20261119.md 的证据来源
    # （阶段 1→8 + 真出 Word，40 章，零 token）。它自带工作区与服务，不依赖上面的
    # 四个服务；不进这个清单的话，"可复跑的证据"没人会记得跑，账又会烂回 G1 那种状态。
    "full": {
        "script": "e2e_full_chain.py",
        "desc": "全链零 token（阶段 1→8 + 出 Word / 40 章 / 两道审批门）",
        "stack": False,
        "browser": False,
        "env": {},
    },
    # 2026-12-01 补登记：这三个套件长期是“手工跑”，没进表 = 一键验收永远跑不到它们。
    # 它们正好覆盖 F4 子项二第三批的面板（分章蓝图 / 讨论任务书 / 定向改写）。
    "branch-sample": {
        "script": "e2e_branch_sample.py",
        "desc": "分章蓝图·分支样例选向（面板开合 / 读回已选 / 提交禁用 / 切章自动收起）",
        "stack": True,
        "browser": True,
        "env": {"NF_E2E_SITE": "http://127.0.0.1:{site}",
                "NF_E2E_MOCK": "http://127.0.0.1:{mock}"},
    },
    "discuss-loop": {
        "script": "e2e_discuss_loop.py",
        "desc": "写作讨论闭环（开题 → 定稿 → 并进规格书 → 写进设定集，走真后端）",
        "stack": True,
        "browser": True,
        # 页面上走**静态站**，API 走**真后端**（两个端口，不能混：
        # 真后端不提供静态页面，拿它当 site 会 404 —— 2026-12-02 踩过）。
        # 必须真后端：mock 不实现 /discuss/decide、/briefing/merge-discuss、
        # /briefing/apply（三条都真写盘），给 mock 等于测了个假的闭环。
        "env": {"NF_E2E_SITE": "http://127.0.0.1:{site}",
                "NF_E2E_REAL": "http://127.0.0.1:{real}"},
    },
    "discuss-brief": {
        "script": "e2e_discuss_brief.py",
        "desc": "分章页·讨论此章（打包任务书到剪贴板 / 无模板占位符 / 无 console error）",
        "stack": True,
        "browser": True,
        "env": {"NF_E2E_SITE": "http://127.0.0.1:{site}",
                "NF_E2E_MOCK": "http://127.0.0.1:{mock}"},
    },
    "field-refine": {
        "script": "e2e_field_refine.py",
        "desc": "定向改写工作台（读当前值 / 生成候选 / 点卡片预填 / 就地改后提交 / 空文本禁用）",
        "stack": True,
        "browser": True,
        "env": {"NF_E2E_SITE": "http://127.0.0.1:{site}",
                "NF_E2E_MOCK": "http://127.0.0.1:{mock}"},
    },
    # 2026-12-20：人物关系编辑器（自带 fixture 静态站 + 路由桩，不依赖四件套）。
    "relation-editor": {
        "script": "e2e_relation_editor.py",
        "desc": "人物关系编辑器（只读 / 编辑 / 类型与强度 / 连线 / 隐藏恢复 / 刷新保留 / 截图）",
        "stack": False,
        "browser": True,
        "env": {},
    },
    "relation-editor-p3": {
        "script": "e2e_relation_p3.py",
        "desc": "人物关系编辑器 P3（箭头 / 平行边 / 阵营 / 章节时间轴 / 人物改名删加 / 搜索 / 导出导入 / 截图）",
        "stack": False,
        "browser": True,
        "env": {},
    },
    # 2026-12-22：章后记录（自带 fixture 工作区 + nf_api + 静态站，不依赖四件套）。
    "chapter-records": {
        "script": "e2e_chapter_records.py",
        "desc": "章后记录面板（事件 / 章报告版本链 / 状态变化 / 待复核 / 作废 / 界面保存 / 截图）",
        "stack": False,
        "browser": True,
        "env": {},
    },
    # 2026-12-22：开卷前体检（自带 fixture 工作区 + nf_api + 静态站，不依赖四件套）。
    "volume-health": {
        "script": "e2e_volume_health.py",
        "desc": "开卷前体检面板（六种原因 / 健康实体不列出 / 阻断来源 / 只读 / 截图）",
        "stack": False,
        "browser": True,
        "env": {},
    },
    # 2026-12-22：世界规则卡（自带 fixture 工作区 + nf_api + 静态站，不依赖四件套）。
    "world-rule-cards": {
        "script": "e2e_world_rule_cards.py",
        "desc": "世界规则卡面板（草稿 / 例外条件效果分开 / 确认 / 放弃 / 刷新保留 / 截图）",
        "stack": False,
        "browser": True,
        "env": {},
    },
    # 2026-12-23：分层状态卡（自带 fixture 工作区 + nf_api + 静态站，不依赖四件套）。
    "layered-cards": {
        "script": "e2e_layered_cards.py",
        "desc": "分层状态卡面板（卷→篇→场景规划卡 / 分卷状态卡 / 章段映射 / 刷新保留 / 截图）",
        "stack": False,
        "browser": True,
        "env": {},
    },
    # 2026-12-23：章后检查（自带 fixture 工作区 + nf_api + 静态站，不依赖四件套）。
    "chapter-check": {
        "script": "e2e_chapter_check.py",
        "desc": "章后检查面板（选章读资料 / 勾选 / 开始检查(假模型) / 疑点与丢弃计数 / 只读 / 截图）",
        "stack": False,
        "browser": True,
        "env": {},
    },
    # 2026-12-23：伏笔账本 / 旧伏笔面板待复核与作废 / 一致性待复核 / 章后检查规则源（自带 fixture）。
    "foreshadow-ledger": {
        "script": "e2e_foreshadow_ledger.py",
        "desc": "伏笔账本（新建/证据/状态/超期/作废）+ 旧伏笔面板待复核与作废 + 一致性待复核 + 章后检查规则源",
        "stack": False,
        "browser": True,
        "env": {},
    },
    # 2026-12-22：关系图卡 8（复用既有关系编辑器夹具：d3-force / 曲线直线 / 双向箭头 / 位置持久化）。
    "relation-card8": {
        "script": "e2e_relation_card8.py",
        "desc": "关系图卡 8（复用 RoleGraph / 8 类关系 / 曲线直线 / 双向箭头 / 位置持久化 / 隐藏不动位）",
        "stack": False,
        "browser": True,
        "env": {},
    },
    # 2026-12-27：成品回写（自带 fixture 工作区 + nf_api 假模型 + 静态站 + 截图）。
    "writeback": {
        "script": "e2e_writeback.py",
        "desc": "成品回写（向导 / 清单放行 / 三栏审稿 / 双链与搜索 / 修订建议 / 通过落沙盒 / 截图）",
        "stack": False,
        "browser": True,
        "env": {},
    },
    # 2026-12-30：写作讨论问答（问卷 1230）。自带 fixture 工作区 + nf_api 假模型 + 静态站 + 截图。
    "qa": {
        "script": "e2e_qa_panel.py",
        "desc": "写作讨论问答（入口唯一 / AI 出题 / 六态 / 记录 / 并进讨论与规格书 / 总则逐题 / 截图）",
        "stack": False,
        "browser": True,
        "env": {},
    },
    # 2026-12-30：写前裁定卡 + 事实记录（P0-1 第二刀）。自带 fixture 工作区 + nf_api + 静态站 + 截图。
    "prewrite": {
        "script": "e2e_prewrite_panel.py",
        "desc": "写前裁定（入口唯一 / 事实记录 / 本章裁定卡 / 写前检查 / 落盘回读 / 截图）",
        "stack": False,
        "browser": True,
        "env": {},
    },
}

# 默认端口：与各脚本历史默认值一致，便于对照旧文档
DEFAULT_PORTS = {"site": 8091, "mock": 8798, "cold": 8797, "real": 8799,
                 "metrics_api": 18767, "discuss_api": 18766, "stop_api": 18791,
                 "para_api": 18792, "rewrite_api": 18793,
                 "short_api_a": 18795, "short_api_b": 18796,
                 "judge_api": 18808, "judge_site": 18806}


# ---------------------------------------------------------------------------
# 端口与探活
# ---------------------------------------------------------------------------
def _connectable(port: int) -> bool:
    """有人在听（含别人设了 SO_REUSEADDR 的监听）。"""
    s = socket.socket()
    s.settimeout(0.5)
    try:
        s.connect(("127.0.0.1", port))
        return True
    except OSError:
        return False
    finally:
        s.close()


def port_free(port: int) -> bool:
    """端口真空闲才算空闲。

    ⚠️ 只靠 bind 试探**不够**（2026-11-17 反证实测）：Windows 上对端 socket 设了
    `SO_REUSEADDR` 时，本进程再 bind 同一端口照样成功 —— 于是"空闲"判定通过，
    起服务时一撞就死。所以先 connect（有人在听 = 不空闲），再 bind（不设 REUSEADDR）
    兜住"已 bind 未 listen / TIME_WAIT"的残留。
    """
    if _connectable(port):
        return False
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", port))
        return True
    except OSError:
        return False
    finally:
        s.close()


def pick_port(start: int, span: int = 40) -> int:
    """从 start 往后找空闲端口。找不到直接抛 —— 静默退回被占端口等于埋假红。"""
    for p in range(start, start + span):
        if port_free(p):
            return p
    raise RuntimeError("端口 %d~%d 全被占用，无法起 e2e 服务" % (start, start + span - 1))


def http_ok(url: str, timeout: float = 2.0) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status < 500
    except Exception:                                       # noqa: BLE001
        return False


def wait_http(url: str, timeout: float = 30.0) -> bool:
    t0 = time.time()
    while time.time() - t0 < timeout:
        if http_ok(url):
            return True
        time.sleep(0.4)
    return False


# ---------------------------------------------------------------------------
# 服务栈（静态 + mock + 冷启动 mock + 真后端）
# ---------------------------------------------------------------------------
class Service:
    def __init__(self, name: str, cmd, health_url: str, log_path: Path):
        self.name = name
        self.cmd = cmd
        self.health_url = health_url
        self.log_path = log_path
        self.proc = None
        self.fh = None

    def start(self) -> bool:
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self.fh = open(self.log_path, "wb")
        self.proc = subprocess.Popen(self.cmd, cwd=str(ROOT), stdout=self.fh,
                                     stderr=subprocess.STDOUT)
        return True

    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def stop(self):
        if self.proc is not None and self.proc.poll() is None:
            try:
                self.proc.terminate()
                self.proc.wait(timeout=8)
            except Exception:                               # noqa: BLE001
                try:
                    self.proc.kill()
                    self.proc.wait(timeout=5)
                except Exception:                           # noqa: BLE001
                    pass
        # ⚠️ 收尾必须**确认它真的死了**（2026-12-02 实测）：
        # 跑了六七轮完整验收之后，机器上留下了 4 个 `http.server`（8091-8094）
        # 与 2 个 mock（8797/8798）。它们不会自己退，会一直占着端口与连接，
        # 累积到一定程度后 Windows 报 `net::ERR_NO_BUFFER_SPACE` ——
        # 表现是 e2e 随机在某些页面报“console 有错”，而**单跑那套就全绿**，
        # 极容易被误判成产品回归（我为此多查了一轮）。
        # 这里再确认一次；还活着就 kill 并打日志（不静默）。
        if self.proc is not None and self.proc.poll() is None:
            try:
                self.proc.kill()
                self.proc.wait(timeout=5)
            except Exception:                               # noqa: BLE001
                pass
            if self.proc.poll() is None:
                print("[run_all] WARN 服务 %s（PID %s）收尾没停掉，请手动检查"
                      % (self.name, getattr(self.proc, "pid", "?")))
        try:
            if self.fh is not None:
                self.fh.close()
        except OSError:
            pass


class Stack:
    """四个服务。端口在构造时已定为空闲端口。"""

    def __init__(self, py: str, ports: dict):
        self.py = py
        self.ports = ports
        self.services: list[Service] = []
        self.error = ""

    def _log(self, name):
        return ROOT / "Temp" / "e2e_run_all" / (name + ".log")

    def start_all(self) -> str:
        """起全部并等健康。返回空串=就绪；否则返回人话原因。"""
        p = self.ports
        specs = [
            ("static", [self.py, "-m", "http.server", str(p["site"]),
                        "--directory", str(DIST)],
             "http://127.0.0.1:%d/index.html" % p["site"]),
            ("mock", [self.py, str(E2E / "mock_nf_api_state.py"), "--port", str(p["mock"])],
             "http://127.0.0.1:%d/state" % p["mock"]),
            ("cold", [self.py, str(E2E / "mock_nf_api_state.py"), "--port", str(p["cold"]),
                      "--cold"],
             "http://127.0.0.1:%d/state" % p["cold"]),
            ("real", [self.py, str(ROOT / "scripts" / "nf_api.py"), "--port", str(p["real"]),
                      "--allow-fake", "--root", str(E2E / "fixture_project")],
             "http://127.0.0.1:%d/health" % p["real"]),
        ]
        for name, cmd, health in specs:
            svc = Service(name, cmd, health, self._log(name))
            svc.start()
            self.services.append(svc)
            # 端口刚才是空的，但抢跑（别的进程同时占）会让 python 立刻退出。
            # 立刻退出就当场说清，别等到下面 30 秒超时。
            time.sleep(0.25)
            if not svc.alive():
                self.error = "%s 服务起不来（端口 %d 可能刚被占）—— 日志：%s" % (
                    name, self.ports.get({"static": "site"}.get(name, name), 0), svc.log_path)
                return self.error
        down = [s.name for s in self.services if not wait_http(s.health_url)]
        if down:
            self.error = "服务未就绪：%s（日志在 Temp/e2e_run_all/）" % "、".join(down)
            return self.error
        # ⚠️ 探活通过 ≠ 这个端口上是**我起的那个**服务（2026-12-01 实测）：
        # `/health` 对任何绒花墨坊实例都回 200。端口被别人的 mock 占着时，
        # 本进程的 nf_api 会启动失败退出（日志里写得清清楚楚），而下面对着
        # 别人的 mock 探活成功 —— 于是整套 e2e 跑在**错的后端**上，
        # 报出来的是“下一步 = 运行阶段 3 / 版本号 v0.1.0-mock”这种
        # 既不像产品坏了、又永远复现不了的失败。
        # 判据：起完服务要**再确认进程还活着**，死了就当场说清端口被谁占。
        dead = [s.name for s in self.services if not s.alive()]
        if dead:
            self.error = (
                "服务起来了但进程已退出：%s —— 端口多半被别的实例占用"
                "（日志 Temp/e2e_run_all/*.log 里会写明 project_root）。"
                "处置：关掉占用者，或让 run_all 换端口重跑。" % "、".join(dead))
            return self.error
        return ""

    def stop_all(self):
        for s in self.services:
            s.stop()


# ---------------------------------------------------------------------------
# 单套件执行
# ---------------------------------------------------------------------------
def check_prereq(suite: dict) -> str:
    """返回空串=可跑；否则返回 SKIP 原因。"""
    script = E2E / suite["script"]
    if not script.exists():
        return "脚本不存在：%s" % suite["script"]
    if suite.get("browser"):
        import importlib.util
        if importlib.util.find_spec("playwright") is None:
            return "未装 playwright（pip install playwright && playwright install chromium）"
        if not (DIST / "index.html").exists():
            return "console/renderer/dist/index.html 不存在（先 npm run build）"
    return ""


def run_suite(key: str, suite: dict, py: str, stack: Stack | None, ports: dict,
              timeout: int) -> dict:
    skip = check_prereq(suite)
    if skip:
        return {"key": key, "status": "SKIP", "tail": skip, "secs": 0.0}

    env = dict(os.environ)
    for name, tpl in (suite.get("env") or {}).items():
        try:
            env[name] = tpl.format(**ports)
        except KeyError:
            pass
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUNBUFFERED"] = "1"   # 不缓冲，进度行才能实时出来

    # 流式打印：ux 那套要跑好几分钟，憋到最后一次性输出会让人以为卡死
    # （2026-11-17 第一版就是这样，跑了 5 分钟屏幕上什么都没有）。
    t0 = time.time()
    proc = subprocess.Popen([py, str(E2E / suite["script"])], cwd=str(ROOT), env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding="utf-8", errors="replace", bufsize=1)
    lines: list[str] = []
    timed_out = False
    assert proc.stdout is not None
    for line in proc.stdout:
        print(line, end="")
        lines.append(line.rstrip("\n"))
        if time.time() - t0 > timeout:
            timed_out = True
            proc.kill()
            break
    try:
        proc.wait(timeout=30)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=10)
    secs = time.time() - t0

    if timed_out:
        return {"key": key, "status": "FAIL", "tail": "超时（%ds）" % timeout, "secs": secs}

    summary = [ln for ln in lines if ln.startswith("合计:") or ln.startswith("失败项:")
               or ln.startswith("通过 ")]
    tail = "；".join(s.strip() for s in summary) or (lines[-1].strip() if lines else "")
    status = "PASS" if proc.returncode == 0 else "FAIL"
    return {"key": key, "status": status, "tail": tail[:400], "secs": secs}


# ---------------------------------------------------------------------------
def main(argv=None) -> int:
    # 许可协议总闸（2026-11-18）：e2e 跑在 tests/e2e/fixture_project 上，那个根从没
    # 被人签过字；不豁免就会满屏 403（而且看起来像“界面全坏了”）。
    # 放在这里而不是各套件里：服务与套件子进程都继承本进程环境，一处生效。
    # 真拦的判据不在 e2e，见 tests/http/test_license_http.py。
    os.environ["NF_LICENSE_ACK"] = "1"
    # 同一个豁免的另一面（2026-12-01）：服务端全程认为“已签字”，于是
    # `settle_disclaimer` 里那条“首启强制免责声明弹出”在**几乎所有**套件里
    # 必然报 FAIL —— 不是产品回归，是这个豁免的直接后果。
    # 但 ux 例外：它跑的是 mock（不读 NF_LICENSE_ACK），首启门真的会弹，
    # 那条断言必须留着验。具体开哪个开关放在 keys 解析之后（那里才知道 --only）。
    ap = argparse.ArgumentParser(description="e2e 一键验收（起服务→跑→收尾）")
    ap.add_argument("--only", default="", help="逗号分隔的套件名（默认全部）")
    ap.add_argument("--list", action="store_true", help="列出套件")
    ap.add_argument("--timeout", type=int, default=1800, help="单套件超时秒数（默认 1800）")
    ap.add_argument("--keep-services", action="store_true", help="跑完不杀服务（自己收尾）")
    a = ap.parse_args(argv)

    if a.list:
        print("可用套件：")
        for k, s in SUITES.items():
            print("  %-12s %s%s" % (k, s["desc"],
                                    "  [需四个服务]" if s["stack"] else ""))
        return 0

    keys = [k.strip() for k in a.only.split(",") if k.strip()] or list(SUITES)
    # ux 用 mock → 首启门对它有效，不禁用；其余套件（尤其起真 nf_api 的）
    # 因 NF_LICENSE_ACK=1 全程视为已签字，首启门不可能弹，禁用以免整轮假红。
    os.environ["NF_E2E_MULTI_SUITE"] = "1" if len(keys) > 1 else "0"
    os.environ["NF_E2E_NO_FIRST_RUN"] = "0" if "ux" in keys else "1"
    unknown = [k for k in keys if k not in SUITES]
    if unknown:
        print("[run_all] 不认识的套件：%s（--list 看清单）" % "、".join(unknown))
        return 2

    py = sys.executable
    print("=" * 70)
    print("e2e 一键验收 · 解释器 %s" % py)
    print("=" * 70)

    # ⚠️ 必须**排除已挑过的端口**（2026-12-01 实测踩过）：
    # 逐个独立 pick_port 时，两个服务会挑到同一个号 —— 日志里出现
    # “mock 8800 / 真后端 8800”，后者 bind 失败退出，而探活又对着
    # 前者的 mock 成功，于是整套 e2e 跑在错的后端上，报出永远复现不了的失败。
    ports, _used = {}, set()
    for _k, _v in DEFAULT_PORTS.items():
        _p = pick_port(_v)
        while _p in _used:
            _p = pick_port(_p + 1)
        ports[_k] = _p
        _used.add(_p)
    need_stack = any(SUITES[k]["stack"] for k in keys)
    stack = None
    if need_stack:
        stack = Stack(py, ports)
        print("[run_all] 起服务：静态 %(site)d / mock %(mock)d / 冷启动 %(cold)d / "
              "真后端 %(real)d（夹具根 tests/e2e/fixture_project）" % ports)
        err = stack.start_all()
        if err:
            print("[run_all] 服务起不来 —— %s" % err)
            stack.stop_all()
            return 1
        print("[run_all] 四个服务就绪。")
    else:
        # 只跑自带服务的套件时，也把端口挑好注入（它们内部会自己起）
        print("[run_all] 本组套件自带服务，端口：%s" % ", ".join(
            "%s=%d" % (k, v) for k, v in ports.items() if k in
            ("site", "metrics_api", "discuss_api", "stop_api", "para_api", "rewrite_api",
             "short_api_a", "short_api_b")))

    results = []
    try:
        for k in keys:
            print("\n" + "-" * 70)
            print("[run_all] 跑 %s —— %s" % (k, SUITES[k]["desc"]))
            print("-" * 70)
            r = run_suite(k, SUITES[k], py, stack, ports, a.timeout)
            results.append(r)
            print("[run_all] %s → %s（%.1fs）" % (k, r["status"], r["secs"]))
    finally:
        if stack is not None and not a.keep_services:
            stack.stop_all()
            print("\n[run_all] 已收尾：只杀了自己起的 4 个服务进程。")

    print("\n" + "=" * 70)
    print("汇总")
    for r in results:
        print("  %-12s %-5s %6.1fs  %s" % (r["key"], r["status"], r["secs"], r["tail"]))
    bad = [r for r in results if r["status"] == "FAIL"]
    skipped = [r for r in results if r["status"] == "SKIP"]
    print("  —— 通过 %d / 失败 %d / 未执行 %d" % (
        len(results) - len(bad) - len(skipped), len(bad), len(skipped)))
    print("=" * 70)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
